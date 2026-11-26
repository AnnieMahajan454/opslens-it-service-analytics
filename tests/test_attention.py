import pandas as pd

from opslens.attention import build_attention_queue

AS_OF = pd.Timestamp("2016-05-31 15:00")
SERVICES = pd.DataFrame({"service_id": ["HIGH", "LOW"], "criticality": [1, 3], "owner_team": ["T1", "T2"]})


def incident(number, priority, service="LOW", age=5.0, sla="Within target", owner="Assigned", since_update=1.0):
    return dict(incident_number=number, is_open=True, priority_level=priority, priority=f"{priority} - x",
                category="Category 1", service_id=service, sla_status=sla, ownership_status=owner,
                hours_since_update=since_update, current_state="Active", assignment_group="Group 1", age_hours=age)


def alert(alert_id, severity, acked, minutes_open, related=None, service="HIGH"):
    return dict(alert_id=alert_id, status="open", severity=severity, service_id=service, acknowledged=acked,
                first_detected_at=AS_OF - pd.Timedelta(minutes=minutes_open), related_incident_number=related,
                alert_name="x", resource_name="h")


NO_CHANGES = pd.DataFrame(columns=["change_id", "status", "planned_start", "planned_end", "actual_end",
                                   "service_id", "short_description", "risk_level", "assignment_group"])
FRESH = pd.DataFrame({"source_name": ["alerts"], "freshness_status": ["fresh"], "note": [None],
                      "hours_behind_as_of": [0.0]})


def queue(incidents, alerts=(), freshness=FRESH):
    alerts_df = pd.DataFrame(list(alerts), columns=list(alert("a", "warning", True, 1).keys()))
    incidents_df = pd.DataFrame(incidents, columns=list(incident("x", 1).keys()))
    return build_attention_queue(incidents_df, alerts_df, NO_CHANGES, SERVICES, freshness, AS_OF)


def test_scores_are_additive_and_explained():
    q = queue([incident("INC1", 1, service="HIGH", sla="Breached", owner="No assignment group")])
    row = q.iloc[0]
    assert row["score"] == 50 + 20 + 20 + 25 + 20   # P1, new, high service, breached, no group
    assert "no assignment group" in row["reasons"]
    assert row["suggested_action"] == "Route the ticket to a resolver group"


def test_ordering_threshold_and_tie_break():
    q = queue([incident("LOWP3", 3, age=100), incident("P1OLD", 1, age=200), incident("P1NEW", 1, age=30)])
    assert "LOWP3" not in q["item_id"].tolist()          # 10 points is below the threshold
    assert q["item_id"].tolist() == ["P1NEW", "P1OLD"]  # equal score, newer first
    assert q["queue_rank"].tolist() == [1, 2]


def test_unacknowledged_critical_alert_ranks_above_acknowledged_warning():
    q = queue([], [alert("WARN", "warning", True, 60), alert("CRIT", "critical", False, 45)])
    assert q.iloc[0]["item_id"] == "CRIT"
    assert "unacknowledged alert" in q.iloc[0]["reasons"]
    assert "WARN" not in q["item_id"].tolist()  # 15 + 20 = 35, below threshold


def test_failed_source_is_put_near_the_top():
    failed = pd.DataFrame({"source_name": ["alerts"], "freshness_status": ["failed"], "note": ["x"],
                           "hours_behind_as_of": [0.1]})
    q = queue([incident("INC1", 1, service="HIGH")], freshness=failed)
    assert q.iloc[0]["item_type"] == "Data source"
