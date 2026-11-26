import pandas as pd

from conftest import event, frame
from opslens.incidents import build_incidents, clean_events
from opslens.validation import Issues


def build(rows, as_of, category_map=None):
    issues = Issues("incidents")
    events = clean_events(frame(rows), issues)
    return build_incidents(events, as_of, category_map or {}, issues).set_index("incident_number"), issues


def test_placeholders_become_null_and_invalid_state_is_fixed():
    issues = Issues("incidents")
    df = clean_events(frame([event("INC1", "-100", "31/5/2016 11:00", 0)]), issues)
    assert df["incident_state"].isna().all()
    assert df["cmdb_ci"].isna().all()  # "?" -> null
    assert issues.to_frame()["rule"].tolist() == ["invalid_incident_state"]


def test_duplicate_events_and_unusable_rows_are_rejected():
    issues = Issues("incidents")
    rows = [event("INC1", "New", "31/5/2016 11:00", 0), event("INC1", "New", "31/5/2016 11:00", 0),
            event("INC2", "New", "31/5/2016 11:00", 0, opened="?")]
    df = clean_events(frame(rows), issues)
    assert len(df) == 1
    assert sorted(issues.to_frame()["rule"]) == ["duplicate_event", "missing_required_field"]


def test_state_is_taken_at_as_of_and_future_events_ignored(as_of):
    rows = [event("INC1", "New", "31/5/2016 10:05", 0),
            event("INC1", "Active", "31/5/2016 11:00", 1),
            event("INC1", "Resolved", "31/5/2016 18:00", 2, resolved="31/5/2016 18:00")]  # after as-of
    inc, _ = build(rows, as_of)
    assert inc.loc["INC1", "current_state"] == "Active"
    assert inc.loc["INC1", "is_open"]
    assert inc.loc["INC1", "event_count"] == 2


def test_leaked_future_resolution_time_is_not_used_for_open_incident(as_of):
    # source rows carry the final resolved_at even while the incident is still open
    rows = [event("INC1", "Active", "31/5/2016 11:00", 0, resolved="1/6/2016 09:00")]
    inc, _ = build(rows, as_of)
    assert pd.isna(inc.loc["INC1", "resolved_at"])
    assert pd.isna(inc.loc["INC1", "resolution_hours"])


def test_resolution_hours_and_missing_resolved_at(as_of):
    rows = [event("INC1", "Resolved", "31/5/2016 12:30", 0, resolved="31/5/2016 12:30"),
            event("INC2", "Closed", "31/5/2016 12:30", 0, resolved="?", closed="31/5/2016 12:30")]
    inc, issues = build(rows, as_of)
    assert inc.loc["INC1", "resolution_hours"] == 2.5
    assert pd.isna(inc.loc["INC2", "resolution_hours"])
    assert "missing_resolved_at" in inc.loc["INC2", "quality_flags"]
    assert "missing_resolved_at" in issues.to_frame()["rule"].tolist()


def test_sla_uses_source_flag_for_resolved_and_targets_for_open(as_of):
    rows = [
        event("MET", "Resolved", "31/5/2016 11:00", 0, resolved="31/5/2016 11:00", made_sla="true"),
        event("MISS", "Resolved", "31/5/2016 11:00", 0, resolved="31/5/2016 11:00", made_sla="false"),
        event("P1LATE", "Active", "31/5/2016 11:00", 0, opened="31/5/2016 10:00", priority="1 - Critical"),  # 5h > 4h
        event("P1SOON", "Active", "31/5/2016 12:00", 0, opened="31/5/2016 11:50", priority="1 - Critical"),  # 3h10 of 4h
        event("P3OK", "New", "31/5/2016 11:00", 0, opened="31/5/2016 10:00"),
    ]
    inc, _ = build(rows, as_of)
    assert inc.loc["MET", "sla_status"] == "Met"
    assert inc.loc["MISS", "sla_status"] == "Missed"
    assert inc.loc["P1LATE", "sla_status"] == "Breached"
    assert inc.loc["P1SOON", "sla_status"] == "Due soon"
    assert inc.loc["P3OK", "sla_status"] == "Within target"
    assert inc.loc["P3OK", "sla_basis"] == "reference target"
    assert inc.loc["P1LATE", "sla_due_at"] == pd.Timestamp("2016-05-31 14:00")


def test_ownership_and_service_mapping(as_of):
    rows = [event("A", "New", "31/5/2016 11:00", 0, group="?", person="?"),
            event("B", "New", "31/5/2016 11:00", 0, person="?", category="Category 9"),
            event("C", "New", "31/5/2016 11:00", 0)]
    inc, _ = build(rows, as_of, {"Category 9": "SVC01"})
    assert inc.loc["A", "ownership_status"] == "No assignment group"
    assert inc.loc["B", "ownership_status"] == "No individual assignee"
    assert inc.loc["C", "ownership_status"] == "Assigned"
    assert inc.loc["B", "service_id"] == "SVC01" and inc.loc["B", "service_mapping"] == "category_map"
    assert inc.loc["C", "service_mapping"] == "unmapped"
