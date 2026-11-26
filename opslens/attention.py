"""Operational attention queue (advisory only - nothing here changes a ticket,
alert or change). Each candidate collects points from simple, named reasons;
the queue is sorted by total points. See docs/business_rules.md.
"""
import pandas as pd

from opslens.config import ALERT_ACK_LIMIT_MINUTES

INCLUDE_THRESHOLD = 50

POINTS = {
    "P1 incident": 50,
    "P2 incident": 30,
    "P3 incident": 10,
    "opened in last 24h": 20,
    "critical alert": 50,
    "warning alert": 15,
    "high-criticality service": 20,
    "medium-criticality service": 10,
    "SLA target breached": 25,
    "SLA target due soon": 15,
    "no assignment group": 20,
    "no individual assignee": 10,
    "not updated for 72h+": 5,
    "unacknowledged alert": 30,
    "no incident linked to critical alert": 10,
    "change overrunning planned window": 30,
    "failed change in last 72h": 40,
    # a broken feed undermines every other number, so it ranks near the top
    "data source failed": 90,
    "data source missing": 90,
    "data source stale": 80,
}

# Suggested action: the first entry whose key matches one of the item's reasons
ACTIONS = [
    ("data source", "Check the extract for this source; treat health of dependent services as Unknown until it recovers"),
    ("no assignment group", "Route the ticket to a resolver group"),
    ("unacknowledged alert", "Acknowledge the alert and decide whether an incident is needed"),
    ("change overrunning", "Contact the change owner: extend the window formally or back out"),
    ("failed change", "Confirm the rollback completed and the service was verified"),
    ("P1 incident", "Confirm major-incident handling and stakeholder updates are in place"),
    ("critical alert", "Confirm an owner is investigating and link the alert to an incident"),
    ("SLA target breached", "Review with the assignment group; escalate or agree a new ETA"),
    ("SLA target due soon", "Check progress before the target passes"),
    ("P2 incident", "Check progress with the assigned team"),
    ("no individual assignee", "Ask the group lead to assign an engineer"),
    ("warning alert", "Review the alert trend; raise an incident if it persists"),
]


def suggest_action(reasons):
    for key, action in ACTIONS:
        if any(key in r for r in reasons):
            return action
    return "Review"


def criticality_reason(level):
    return {1: "high-criticality service", 2: "medium-criticality service"}.get(level)


def score(reasons):
    return sum(POINTS[r] for r in reasons)


def incident_items(incidents, criticality):
    items = []
    for inc in incidents[incidents["is_open"]].itertuples(index=False):
        reasons = []
        if not pd.isna(inc.priority_level) and inc.priority_level in (1, 2, 3):
            reasons.append(f"P{inc.priority_level} incident")
        if inc.age_hours is not None and inc.age_hours <= 24:
            reasons.append("opened in last 24h")
        crit = criticality_reason(criticality.get(inc.service_id))
        if crit:
            reasons.append(crit)
        if inc.sla_status == "Breached":
            reasons.append("SLA target breached")
        elif inc.sla_status == "Due soon":
            reasons.append("SLA target due soon")
        if inc.ownership_status == "No assignment group":
            reasons.append("no assignment group")
        elif inc.ownership_status == "No individual assignee":
            reasons.append("no individual assignee")
        if inc.hours_since_update is not None and inc.hours_since_update >= 72:
            reasons.append("not updated for 72h+")
        items.append({
            "item_type": "Incident",
            "item_id": inc.incident_number,
            "issue": f"{inc.priority} incident in {'unknown category' if pd.isna(inc.category) else inc.category}",
            "service_id": inc.service_id,
            "severity": "Unknown priority" if pd.isna(inc.priority) else inc.priority,
            "current_status": inc.current_state,
            "responsible_team": inc.assignment_group,
            "reasons": reasons,
            "age_hours": inc.age_hours,
        })
    return items


def alert_items(alerts, criticality, owner_team, as_of):
    items = []
    for a in alerts[alerts["status"] == "open"].itertuples(index=False):
        reasons = [f"{a.severity} alert"]
        crit = criticality_reason(criticality.get(a.service_id))
        if crit:
            reasons.append(crit)
        open_minutes = (as_of - a.first_detected_at).total_seconds() / 60
        if not a.acknowledged and open_minutes > ALERT_ACK_LIMIT_MINUTES:
            reasons.append("unacknowledged alert")
        if a.severity == "critical" and pd.isna(a.related_incident_number):
            reasons.append("no incident linked to critical alert")
        items.append({
            "item_type": "Alert",
            "item_id": a.alert_id,
            "issue": f"{a.alert_name} ({a.resource_name})",
            "service_id": a.service_id,
            "severity": a.severity.capitalize(),
            "current_status": "Open - acknowledged" if a.acknowledged else "Open - not acknowledged",
            "responsible_team": owner_team.get(a.service_id),
            "reasons": reasons,
            "age_hours": open_minutes / 60,
        })
    return items


def change_items(changes, criticality, as_of):
    items = []
    for c in changes.itertuples(index=False):
        reasons = []
        if c.status == "in_progress" and c.planned_end < as_of:
            reasons.append("change overrunning planned window")
        recent_failure = c.status == "failed" and not pd.isna(c.actual_end) and as_of - c.actual_end <= pd.Timedelta(hours=72)
        if recent_failure:
            reasons.append("failed change in last 72h")
        if not reasons:
            continue
        crit = criticality_reason(criticality.get(c.service_id))
        if crit:
            reasons.append(crit)
        items.append({
            "item_type": "Change",
            "item_id": c.change_id,
            "issue": c.short_description,
            "service_id": c.service_id,
            "severity": f"{c.risk_level.capitalize()} risk",
            "current_status": c.status.replace("_", " "),
            "responsible_team": c.assignment_group,
            "reasons": reasons,
            "age_hours": (as_of - c.planned_start).total_seconds() / 3600,
        })
    return items


def source_items(freshness):
    items = []
    for f in freshness[freshness["freshness_status"] != "fresh"].itertuples(index=False):
        items.append({
            "item_type": "Data source",
            "item_id": f.source_name,
            "issue": f"{f.source_name} data is {f.freshness_status}: {f.note}",
            "service_id": None,
            "severity": "Data quality",
            "current_status": f.freshness_status,
            "responsible_team": "OpsLens pipeline owner",
            "reasons": [f"data source {f.freshness_status}"],
            "age_hours": f.hours_behind_as_of,
        })
    return items


def build_attention_queue(incidents, alerts, changes, services, freshness, as_of):
    criticality = dict(zip(services["service_id"], services["criticality"]))
    owner_team = dict(zip(services["service_id"], services["owner_team"]))

    items = (incident_items(incidents, criticality) + alert_items(alerts, criticality, owner_team, as_of)
             + change_items(changes, criticality, as_of) + source_items(freshness))
    for item in items:
        item["score"] = score(item["reasons"])
        item["suggested_action"] = suggest_action(item["reasons"])

    queue = pd.DataFrame(items, columns=["item_type", "item_id", "issue", "service_id", "severity", "current_status",
                                         "responsible_team", "reasons", "age_hours", "score", "suggested_action"])
    queue = queue[queue["score"] >= INCLUDE_THRESHOLD]
    # Highest score first; among equal scores the newer item first ("what is going wrong now")
    queue = queue.sort_values(["score", "age_hours", "item_id"], ascending=[False, True, True], na_position="first")
    queue["reasons"] = queue["reasons"].map(", ".join)
    queue.insert(0, "queue_rank", range(1, len(queue) + 1))
    queue.insert(1, "as_of", as_of)
    return queue.reset_index(drop=True)
