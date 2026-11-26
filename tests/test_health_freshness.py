import pandas as pd

from opslens.freshness import freshness_status
from opslens.health import ServiceSignals, classify


def sig(**kw):
    base = dict(service_id="S", monitoring_signal="ok", incident_signal="ok")
    base.update(kw)
    return ServiceSignals(**base)


def test_healthy_requires_both_signals():
    assert classify(sig())[0:2] == ("Healthy", "H6")


def test_missing_data_is_unknown_not_healthy():
    assert classify(sig(monitoring_signal="not monitored"))[0] == "Unknown"
    assert classify(sig(incident_signal="not mapped"))[0] == "Unknown"
    status, rule, _, conflicts = classify(sig(monitoring_signal="failed"))
    assert (status, rule) == ("Unknown", "H5")
    assert any("monitoring data failed" in c for c in conflicts)


def test_disruption_rules():
    assert classify(sig(recent_p1=["INC1"]))[1] == "H1"
    assert classify(sig(critical_alerts=["A1"]))[0:2] == ("Disrupted", "H2")


def test_maintenance_is_separate_from_disruption():
    status, rule, _, conflicts = classify(sig(changes_in_progress=["C1"], critical_alerts=["A1"]))
    assert (status, rule) == ("Maintenance", "H3")
    assert any("during a change" in c for c in conflicts)


def test_p1_during_change_stays_disrupted_without_claiming_cause():
    status, _, _, conflicts = classify(sig(changes_in_progress=["C1"], recent_p1=["INC1"]))
    assert status == "Disrupted"
    assert any("does not show the change caused it" in c for c in conflicts)


def test_degraded_and_problem_evidence_beats_missing_data():
    assert classify(sig(warning_alerts=["A1"]))[0] == "Degraded"
    assert classify(sig(recent_p2=["INC2"], monitoring_signal="stale"))[0] == "Degraded"


def test_p1_without_alerts_is_reported_as_conflict():
    assert any("no active alerts" in c for c in classify(sig(recent_p1=["INC1"]))[3])


AS_OF = pd.Timestamp("2016-05-31 15:00")


def test_freshness_statuses():
    assert freshness_status("success", False, None, AS_OF, 2)[0] == "missing"
    assert freshness_status("failed", True, AS_OF, AS_OF, 2)[0] == "failed"
    status, behind, _ = freshness_status("success", True, AS_OF - pd.Timedelta(hours=3), AS_OF, 2)
    assert (status, behind) == ("stale", 3.0)
    assert freshness_status("success", True, AS_OF - pd.Timedelta(hours=1), AS_OF, 2)[0] == "fresh"
    assert freshness_status("success", True, None, AS_OF, None)[0] == "fresh"  # reference data
