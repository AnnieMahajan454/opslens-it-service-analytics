"""Generate the SYNTHETIC change-request and monitoring-alert feeds.

Neither dataset comes from a real system. They are generated once, committed to
data/synthetic/, and treated by the pipeline as if they were exports taken at
the default as-of time (2016-05-31 15:00), so they line up with the replayed
incident log. A handful of deliberately broken rows are appended so the
validation rules have something to catch.

Usage:  python scripts/generate_synthetic_data.py
"""
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from opslens import config  # noqa: E402
from opslens.incidents import build_incidents, clean_events, read_event_log  # noqa: E402
from opslens.validation import Issues  # noqa: E402

SEED = 42
AS_OF = pd.Timestamp(config.DEFAULT_AS_OF)
rng = random.Random(SEED)

SERVICES = pd.read_csv(config.SERVICES_PATH)
MONITORED = SERVICES[SERVICES["monitoring_enabled"]]["service_id"].tolist()
OWNER_TEAM = dict(zip(SERVICES["service_id"], SERVICES["owner_team"]))

RESOURCES = {
    "SVC01": ["mx-gw-01", "mx-gw-02", "chat-app-01"],
    "SVC02": ["idp-ldap-01", "idp-sso-01", "mfa-radius-01"],
    "SVC03": ["core-sw-01", "core-sw-02", "vpn-gw-01", "wan-rtr-03"],
    "SVC04": ["erp-db-01", "erp-app-01", "erp-app-02"],
    "SVC06": ["itsm-app-01", "itsm-db-01"],
    "SVC07": ["web-fe-01", "web-fe-02", "web-lb-01"],
    "SVC08": ["dwh-db-01", "etl-node-01"],
    "SVC09": ["mdm-01", "patch-srv-01"],
    "SVC10": ["pay-api-01", "pay-api-02", "pay-db-01"],
}

ALERT_TYPES = [
    ("infra-metrics", "CPU utilisation above 90%"),
    ("infra-metrics", "Disk usage above 85%"),
    ("infra-metrics", "Memory utilisation above 90%"),
    ("synthetic-probe", "HTTP health check failing"),
    ("synthetic-probe", "Login transaction slower than 5s"),
    ("app-apm", "Error rate above 2%"),
    ("app-apm", "p95 response time above 2s"),
    ("log-monitor", "Repeated authentication failures"),
    ("log-monitor", "Application service restarted"),
]

CHANGE_TEMPLATES = {
    "standard": ["Monthly OS patching", "Certificate renewal", "Add capacity to storage pool",
                 "Firewall rule update", "Database index maintenance"],
    "normal": ["Application version upgrade", "Network switch firmware upgrade", "Database minor version upgrade",
               "Load balancer configuration change", "Integration endpoint migration"],
    "emergency": ["Hotfix for production defect", "Emergency security patch", "Revert faulty configuration"],
}


def minute(ts):
    return pd.Timestamp(ts).floor("min")


def owner():
    return f"Change Owner {rng.randint(1, 24):02d}"


def load_incidents():
    issues = Issues("incidents")
    events = clean_events(read_event_log(config.INCIDENT_LOG_PATH), issues)
    category_map = pd.read_csv(config.CATEGORY_MAP_PATH).set_index("category")["service_id"].to_dict()
    return build_incidents(events, AS_OF, category_map, issues)


def generate_changes():
    rows = []
    n = 0

    def add(**kw):
        nonlocal n
        n += 1
        kw.setdefault("change_id", f"CHG{30000 + n:07d}")
        kw.setdefault("change_owner", owner())
        kw.setdefault("assignment_group", OWNER_TEAM[kw["service_id"]])
        rows.append(kw)

    # Background history: 45 days back to 21 days ahead of the as-of time
    for _ in range(110):
        change_type = rng.choices(["standard", "normal", "emergency"], weights=[55, 37, 8])[0]
        risk = {"standard": "low", "normal": rng.choice(["low", "medium", "medium", "high"]),
                "emergency": rng.choice(["medium", "high"])}[change_type]
        service = rng.choice(SERVICES["service_id"].tolist())
        start = minute(AS_OF - pd.Timedelta(days=45) + pd.Timedelta(minutes=rng.randint(0, 66 * 24 * 60)))
        if change_type != "emergency":
            # planned work goes into the evening window
            start = start.normalize() + pd.Timedelta(hours=rng.choice([18, 19, 20, 21, 22]))
        end = start + pd.Timedelta(minutes=rng.choice([30, 60, 90, 120, 180, 240]))

        # only the scenarios below are in progress right now
        if start <= AS_OF + pd.Timedelta(hours=1) and end >= AS_OF - pd.Timedelta(hours=2):
            start, end = start - pd.Timedelta(days=1), end - pd.Timedelta(days=1)

        if end < AS_OF:
            status = rng.choices(["completed", "failed", "cancelled"], weights=[86, 6, 8])[0]
        else:
            status = "scheduled"

        actual_start = actual_end = outcome = None
        if status in ("completed", "failed"):
            actual_start = start + pd.Timedelta(minutes=rng.randint(0, 15))
            actual_end = actual_start + (end - start) + pd.Timedelta(minutes=rng.randint(-20, 40))
            outcome = "failed_rolled_back" if status == "failed" else rng.choices(
                ["successful", "successful_with_issues"], weights=[90, 10])[0]
        created = start - pd.Timedelta(days=rng.randint(1, 10))
        updated = min(actual_end or created, AS_OF - pd.Timedelta(minutes=5))

        add(short_description=rng.choice(CHANGE_TEMPLATES[change_type]), change_type=change_type,
            risk_level=risk, service_id=service, planned_start=start, planned_end=end,
            actual_start=actual_start, actual_end=actual_end, status=status,
            implementation_outcome=outcome, updated_at=updated)

    # Scenarios that are active at the as-of time
    add(short_description="Core switch firmware upgrade (site A)", change_type="normal", risk_level="high",
        service_id="SVC03", planned_start=AS_OF.normalize() + pd.Timedelta(hours=12),
        planned_end=AS_OF.normalize() + pd.Timedelta(hours=14), actual_start=AS_OF.normalize() + pd.Timedelta(hours=12, minutes=5),
        actual_end=None, status="in_progress", implementation_outcome=None,
        updated_at=AS_OF - pd.Timedelta(minutes=25))
    add(short_description="Emergency patch for ERP invoice batch job", change_type="emergency", risk_level="medium",
        service_id="SVC04", planned_start=AS_OF - pd.Timedelta(hours=1, minutes=30),
        planned_end=AS_OF + pd.Timedelta(hours=1), actual_start=AS_OF - pd.Timedelta(hours=1, minutes=20),
        actual_end=None, status="in_progress", implementation_outcome=None,
        updated_at=AS_OF - pd.Timedelta(minutes=40))
    add(short_description="Service desk platform version upgrade", change_type="normal", risk_level="medium",
        service_id="SVC06", planned_start=AS_OF.normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=19),
        planned_end=AS_OF.normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=22),
        actual_start=AS_OF.normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=19, minutes=2),
        actual_end=AS_OF.normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=21, minutes=10),
        status="failed", implementation_outcome="failed_rolled_back",
        updated_at=AS_OF.normalize() - pd.Timedelta(days=1) + pd.Timedelta(hours=21, minutes=15))
    add(short_description="SSO identity provider certificate rotation", change_type="normal", risk_level="high",
        service_id="SVC02", planned_start=AS_OF.normalize() + pd.Timedelta(days=2, hours=20),
        planned_end=AS_OF.normalize() + pd.Timedelta(days=2, hours=22), actual_start=None, actual_end=None,
        status="scheduled", implementation_outcome=None, updated_at=AS_OF - pd.Timedelta(hours=3))

    df = pd.DataFrame(rows)

    # Deliberately invalid rows for the validation rules
    bad = [
        df.iloc[5].to_dict(),                                                   # exact duplicate
        {**df.iloc[10].to_dict(), "change_id": "CHG0039001",
         "planned_end": df.iloc[10]["planned_start"] - pd.Timedelta(hours=1)},  # ends before it starts
        {**df.iloc[11].to_dict(), "change_id": "CHG0039002", "service_id": "SVC99"},  # unknown service
        {**df.iloc[12].to_dict(), "change_id": "CHG0039003", "change_type": "emergency", "risk_level": None},
    ]
    return pd.concat([df, pd.DataFrame(bad)], ignore_index=True)


def generate_alerts(incidents):
    rows = []
    n = 0

    def add(**kw):
        nonlocal n
        n += 1
        kw.setdefault("alert_id", f"ALR{70000 + n:06d}")
        rows.append(kw)

    mapped = incidents[incidents["service_id"].notna()]

    # Background history: resolved alerts over the previous 30 days
    for _ in range(420):
        service = rng.choice(MONITORED)
        source, name = rng.choice(ALERT_TYPES)
        severity = rng.choices(["warning", "critical"], weights=[78, 22])[0]
        first = minute(AS_OF - pd.Timedelta(minutes=rng.randint(180, 30 * 24 * 60)))
        duration = pd.Timedelta(minutes=rng.choice([3, 5, 10, 15, 30, 45, 60, 120, 240]))
        last = first + duration
        acked = rng.random() < (0.9 if severity == "critical" else 0.55)
        ack_at = first + pd.Timedelta(minutes=rng.randint(1, 25)) if acked else None
        if ack_at is not None and ack_at > last:
            ack_at = last

        related = None
        if severity == "critical" and rng.random() < 0.3:
            window = mapped[(mapped["service_id"] == service)
                            & (mapped["opened_at"].between(first - pd.Timedelta(minutes=30), first + pd.Timedelta(hours=2)))]
            if not window.empty:
                related = window.iloc[0]["incident_number"]

        add(alert_source=source, service_id=service, resource_name=rng.choice(RESOURCES[service]),
            alert_name=name, severity=severity, first_detected_at=first, last_detected_at=last,
            occurrence_count=max(1, int(duration / pd.Timedelta(minutes=5))), status="resolved",
            resolved_at=last + pd.Timedelta(minutes=5), acknowledged=acked, acknowledged_at=ack_at,
            acknowledged_by=f"Operator {rng.randint(1, 12):02d}" if acked else None,
            related_incident_number=related)

    def recent_incident(service, priority):
        pool = incidents[(incidents["service_id"] == service) & incidents["is_open"]
                         & (incidents["priority_level"] == priority)].sort_values("opened_at")
        return pool.iloc[-1]["incident_number"] if not pool.empty else None

    def open_alert(service, resource, source, name, severity, first_min_ago, acked, related=None):
        first = AS_OF - pd.Timedelta(minutes=first_min_ago)
        add(alert_source=source, service_id=service, resource_name=resource, alert_name=name,
            severity=severity, first_detected_at=first, last_detected_at=AS_OF - pd.Timedelta(minutes=2),
            occurrence_count=max(1, first_min_ago // 5), status="open", resolved_at=None,
            acknowledged=acked, acknowledged_at=first + pd.Timedelta(minutes=6) if acked else None,
            acknowledged_by="Operator 04" if acked else None, related_incident_number=related)

    # Open alerts at the as-of time
    open_alert("SVC10", "pay-api-01", "app-apm", "Error rate above 5% on /payments", "critical", 47, acked=False)
    open_alert("SVC10", "pay-api-02", "app-apm", "p95 response time above 2s", "warning", 52, acked=True)
    open_alert("SVC01", "mx-gw-02", "infra-metrics", "Outbound mail queue above 5,000 messages", "warning", 95,
               acked=True, related=recent_incident("SVC01", 1))
    open_alert("SVC02", "idp-ldap-01", "synthetic-probe", "Login transaction slower than 5s", "warning", 58, acked=False)
    open_alert("SVC03", "core-sw-01", "infra-metrics", "Interface Te1/0/1 down", "critical", 150, acked=True)
    open_alert("SVC04", "erp-db-01", "infra-metrics", "CPU utilisation above 95%", "critical", 70,
               acked=True, related=recent_incident("SVC04", 1))
    # A resolved warning earlier today keeps the feed's most recent activity close to the as-of time
    add(alert_source="infra-metrics", service_id="SVC08", resource_name="etl-node-01",
        alert_name="Disk usage above 85%", severity="warning", first_detected_at=AS_OF - pd.Timedelta(hours=3),
        last_detected_at=AS_OF - pd.Timedelta(minutes=20), occurrence_count=33, status="resolved",
        resolved_at=AS_OF - pd.Timedelta(minutes=15), acknowledged=True,
        acknowledged_at=AS_OF - pd.Timedelta(hours=2, minutes=50), acknowledged_by="Operator 09",
        related_incident_number=None)

    df = pd.DataFrame(rows)
    bad = [
        df.iloc[3].to_dict(),                                                     # exact duplicate
        {**df.iloc[8].to_dict(), "alert_id": "ALR079001",
         "last_detected_at": df.iloc[8]["first_detected_at"] - pd.Timedelta(minutes=10)},  # time travel
        {**df.iloc[9].to_dict(), "alert_id": "ALR079002", "severity": None},       # missing severity
        {**df.iloc[14].to_dict(), "alert_id": "ALR079003", "service_id": "SVC99"},  # unknown service
        {**df.iloc[15].to_dict(), "alert_id": "ALR079004", "related_incident_number": "INC9999999"},
    ]
    return pd.concat([df, pd.DataFrame(bad)], ignore_index=True)


def write(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, date_format="%Y-%m-%d %H:%M:%S")
    print(f"wrote {len(df):>4} rows to {path.relative_to(config.BASE_DIR)}")


if __name__ == "__main__":
    write(generate_changes(), config.CHANGES_PATH)
    write(generate_alerts(load_incidents()), config.ALERTS_PATH)
