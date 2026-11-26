"""Service health classification.

The rules are checked top to bottom and the first match wins. They are
documented in docs/business_rules.md - keep the two in sync.

  H1 Disrupted    open P1 incident opened within the health window
  H2 Disrupted    open critical alert and no change in progress
  H3 Maintenance  a change is in progress (and no H1 evidence)
  H4 Degraded     open warning alert, or open P2 incident within the window
  H5 Unknown      no problem evidence, but monitoring or incident data is
                  missing / stale, so "healthy" cannot be confirmed
  H6 Healthy      both signals available and fresh, nothing open
"""
from dataclasses import dataclass, field

import pandas as pd

from opslens.config import HEALTH_INCIDENT_WINDOW_HOURS

SOURCE_PROBLEMS = ("stale", "failed", "missing")


@dataclass
class ServiceSignals:
    service_id: str
    monitoring_signal: str            # ok | not monitored | stale | failed | missing
    incident_signal: str              # ok | not mapped | stale | failed | missing
    recent_p1: list = field(default_factory=list)
    recent_p2: list = field(default_factory=list)
    open_incidents: int = 0
    critical_alerts: list = field(default_factory=list)
    unlinked_critical_alerts: list = field(default_factory=list)
    warning_alerts: list = field(default_factory=list)
    changes_in_progress: list = field(default_factory=list)


def classify(s: ServiceSignals):
    """Return (status, rule_id, reason, conflicts)."""
    conflicts = []
    if s.changes_in_progress and s.recent_p1:
        conflicts.append("P1 incident open while a change is in progress - timing overlap alone does not show the change caused it")
    if s.changes_in_progress and s.critical_alerts:
        conflicts.append("critical alert during a change - confirm with the change owner whether it is expected")
    if s.recent_p1 and not s.critical_alerts and not s.warning_alerts and s.monitoring_signal == "ok":
        conflicts.append("P1 incident open but monitoring shows no active alerts")
    if s.unlinked_critical_alerts:
        conflicts.append("critical alert with no linked incident")
    if s.monitoring_signal in SOURCE_PROBLEMS:
        conflicts.append(f"monitoring data {s.monitoring_signal} - alert evidence may be out of date")
    if s.incident_signal in SOURCE_PROBLEMS:
        conflicts.append(f"incident data {s.incident_signal} - incident evidence may be out of date")

    if s.recent_p1:
        return "Disrupted", "H1", f"{len(s.recent_p1)} open P1 incident(s) opened in the last {HEALTH_INCIDENT_WINDOW_HOURS}h", conflicts
    if s.critical_alerts and not s.changes_in_progress:
        return "Disrupted", "H2", f"{len(s.critical_alerts)} open critical alert(s)", conflicts
    if s.changes_in_progress:
        return "Maintenance", "H3", f"{len(s.changes_in_progress)} change(s) in progress", conflicts
    if s.warning_alerts or s.recent_p2:
        parts = []
        if s.warning_alerts:
            parts.append(f"{len(s.warning_alerts)} open warning alert(s)")
        if s.recent_p2:
            parts.append(f"{len(s.recent_p2)} open P2 incident(s) opened in the last {HEALTH_INCIDENT_WINDOW_HOURS}h")
        return "Degraded", "H4", " and ".join(parts), conflicts
    if s.monitoring_signal != "ok" or s.incident_signal != "ok":
        gaps = []
        if s.monitoring_signal != "ok":
            gaps.append(f"monitoring {s.monitoring_signal}")
        if s.incident_signal != "ok":
            gaps.append(f"incidents {s.incident_signal}")
        return "Unknown", "H5", "no problems found, but cannot confirm healthy: " + ", ".join(gaps), conflicts
    return "Healthy", "H6", "monitoring and incident data are current and show no open problems", conflicts


def source_signal(freshness_status):
    return "ok" if freshness_status == "fresh" else freshness_status


def gather_signals(services, mapped_services, incidents, alerts, changes, freshness, as_of):
    """Build one ServiceSignals per service from the integrated tables."""
    status = dict(zip(freshness["source_name"], freshness["freshness_status"]))
    alert_signal = source_signal(status.get("alerts", "missing"))
    incident_signal = source_signal(status.get("incidents", "missing"))

    window_start = as_of - pd.Timedelta(hours=HEALTH_INCIDENT_WINDOW_HOURS)
    open_inc = incidents[incidents["is_open"]]
    recent = open_inc[open_inc["opened_at"] >= window_start]
    open_alerts = alerts[alerts["status"] == "open"]
    active_changes = changes[changes["status"] == "in_progress"]

    signals = []
    for svc in services.itertuples(index=False):
        sid = svc.service_id
        svc_alerts = open_alerts[open_alerts["service_id"] == sid]
        critical = svc_alerts[svc_alerts["severity"] == "critical"]
        signals.append(ServiceSignals(
            service_id=sid,
            monitoring_signal=alert_signal if svc.monitoring_enabled else "not monitored",
            incident_signal=incident_signal if sid in mapped_services else "not mapped",
            recent_p1=recent[(recent["service_id"] == sid) & (recent["priority_level"] == 1)]["incident_number"].tolist(),
            recent_p2=recent[(recent["service_id"] == sid) & (recent["priority_level"] == 2)]["incident_number"].tolist(),
            open_incidents=int((open_inc["service_id"] == sid).sum()),
            critical_alerts=critical["alert_id"].tolist(),
            unlinked_critical_alerts=critical[critical["related_incident_number"].isna()]["alert_id"].tolist(),
            warning_alerts=svc_alerts[svc_alerts["severity"] == "warning"]["alert_id"].tolist(),
            changes_in_progress=active_changes[active_changes["service_id"] == sid]["change_id"].tolist(),
        ))
    return signals


def evidence_text(s: ServiceSignals):
    parts = []
    if s.recent_p1:
        parts.append("P1: " + ", ".join(s.recent_p1))
    if s.recent_p2:
        parts.append("P2: " + ", ".join(s.recent_p2))
    if s.critical_alerts:
        parts.append("critical alerts: " + ", ".join(s.critical_alerts))
    if s.warning_alerts:
        parts.append("warning alerts: " + ", ".join(s.warning_alerts))
    if s.changes_in_progress:
        parts.append("changes in progress: " + ", ".join(s.changes_in_progress))
    parts.append(f"{s.open_incidents} open incident(s) in total")
    return "; ".join(parts)


def build_service_health(signals, as_of):
    rows = []
    for s in signals:
        status, rule_id, reason, conflicts = classify(s)
        rows.append({
            "service_id": s.service_id,
            "as_of": as_of,
            "health_status": status,
            "rule_id": rule_id,
            "reason": reason,
            "evidence": evidence_text(s),
            "conflicts": "; ".join(conflicts) or None,
            "open_incidents": s.open_incidents,
            "recent_p1_incidents": len(s.recent_p1),
            "recent_p2_incidents": len(s.recent_p2),
            "open_critical_alerts": len(s.critical_alerts),
            "open_warning_alerts": len(s.warning_alerts),
            "changes_in_progress": len(s.changes_in_progress),
            "monitoring_signal": s.monitoring_signal,
            "incident_signal": s.incident_signal,
        })
    return pd.DataFrame(rows)
