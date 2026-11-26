import pandas as pd

from opslens.sources import prepare_alerts, prepare_changes
from opslens.validation import Issues


def change(**kw):
    row = dict(change_id="CHG1", short_description="Patch", change_type="normal", risk_level="low",
               service_id="SVC01", change_owner="Owner 1", assignment_group="Team", planned_start="2016-05-30 20:00",
               planned_end="2016-05-30 21:00", actual_start=None, actual_end=None, status="completed",
               implementation_outcome="successful", updated_at="2016-05-30 21:05")
    row.update(kw)
    return row


def alert(**kw):
    row = dict(alert_id="ALR1", alert_source="infra-metrics", service_id="SVC01", resource_name="host-1",
               alert_name="CPU", severity="critical", first_detected_at="2016-05-31 14:00",
               last_detected_at="2016-05-31 14:30", occurrence_count="6", status="open", resolved_at=None,
               acknowledged="false", acknowledged_at=None, acknowledged_by=None, related_incident_number=None)
    row.update(kw)
    return row


def test_change_validation_rules():
    issues = Issues("changes")
    raw = pd.DataFrame([
        change(change_id="OK"),
        change(change_id="OK"),                                     # exact duplicate -> fixed
        change(change_id="BACKWARDS", planned_end="2016-05-30 19:00"),
        change(change_id="NOSVC", service_id="SVC99"),
        change(change_id="NORISK", risk_level=None),
        change(change_id="CONFLICT"), change(change_id="CONFLICT", status="failed"),
    ])
    df = prepare_changes(raw, {"SVC01"}, issues)
    assert df["change_id"].tolist() == ["OK"]
    rules = issues.to_frame().groupby("rule")["action"].first().to_dict()
    assert rules == {"duplicate_row": "fixed", "invalid_time_window": "rejected", "unknown_service": "rejected",
                     "missing_value": "rejected", "conflicting_duplicate_key": "rejected"}


def test_alert_with_unknown_incident_keeps_alert_but_drops_link():
    issues = Issues("alerts")
    raw = pd.DataFrame([alert(alert_id="A1", related_incident_number="INC404"),
                        alert(alert_id="A2", related_incident_number="INC1"),
                        alert(alert_id="A3", severity=None),
                        alert(alert_id="A4", last_detected_at="2016-05-31 13:00")])
    df = prepare_alerts(raw, {"SVC01"}, {"INC1"}, issues).set_index("alert_id")
    assert list(df.index) == ["A1", "A2"]
    assert pd.isna(df.loc["A1", "related_incident_number"])
    assert df.loc["A2", "related_incident_number"] == "INC1"
    assert df["is_synthetic"].all()
