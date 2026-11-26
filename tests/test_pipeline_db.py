"""End-to-end pipeline tests against a real PostgreSQL database.

They use a separate database (<DB_NAME>_test) and small fixture files, and are
skipped when PostgreSQL is not reachable.
"""
import os

import pandas as pd
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError

from conftest import event, frame
from opslens import config, pipeline
from opslens.db import get_engine


@pytest.fixture(scope="module")
def engine():
    try:
        admin = get_engine()
        test_db = f"{os.getenv('DB_NAME')}_test"
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {test_db} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {test_db}"))
    except (OperationalError, RuntimeError) as exc:
        pytest.skip(f"PostgreSQL not available: {exc}")
    eng = create_engine(admin.url.set(database=test_db))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def fixture_files(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    frame([
        event("INC1", "New", "31/5/2016 10:05", 0, opened="31/5/2016 10:00", priority="1 - Critical", category="Category 1"),
        event("INC1", "Active", "31/5/2016 11:00", 1, opened="31/5/2016 10:00", priority="1 - Critical", category="Category 1"),
        event("INC2", "Resolved", "30/5/2016 12:00", 0, opened="30/5/2016 09:00", resolved="30/5/2016 12:00", category="Category 2"),
        event("INC3", "New", "31/5/2016 14:30", 0, opened="31/5/2016 14:00", category="Category 2"),
    ]).to_csv(d / "events.csv", index=False)
    pd.DataFrame([
        dict(service_id="S1", service_name="One", criticality=1, criticality_label="High", owner_team="T1",
             monitoring_enabled="true", description=""),
        dict(service_id="S2", service_name="Two", criticality=2, criticality_label="Medium", owner_team="T2",
             monitoring_enabled="true", description=""),
    ]).to_csv(d / "services.csv", index=False)
    pd.DataFrame({"category": ["Category 1", "Category 2"], "service_id": ["S1", "S2"]}).to_csv(d / "map.csv", index=False)
    pd.DataFrame([dict(change_id="CHG1", short_description="Patch", change_type="standard", risk_level="low",
                       service_id="S2", change_owner="O1", assignment_group="T2", planned_start="2016-05-30 20:00",
                       planned_end="2016-05-30 21:00", actual_start="2016-05-30 20:00", actual_end="2016-05-30 20:50",
                       status="completed", implementation_outcome="successful", updated_at="2016-05-31 14:00")]
                 ).to_csv(d / "changes.csv", index=False)
    pd.DataFrame([dict(alert_id="A1", alert_source="probe", service_id="S1", resource_name="h1", alert_name="down",
                       severity="critical", first_detected_at="2016-05-31 14:00", last_detected_at="2016-05-31 14:55",
                       occurrence_count=10, status="open", resolved_at=None, acknowledged="false",
                       acknowledged_at=None, acknowledged_by=None, related_incident_number="INC1")]
                 ).to_csv(d / "alerts.csv", index=False)
    return d


@pytest.fixture(autouse=True)
def use_fixtures(monkeypatch, fixture_files):
    monkeypatch.setattr(config, "INCIDENT_LOG_PATH", fixture_files / "events.csv")
    monkeypatch.setattr(config, "SERVICES_PATH", fixture_files / "services.csv")
    monkeypatch.setattr(config, "CATEGORY_MAP_PATH", fixture_files / "map.csv")
    monkeypatch.setattr(config, "CHANGES_PATH", fixture_files / "changes.csv")
    monkeypatch.setattr(config, "ALERTS_PATH", fixture_files / "alerts.csv")


def counts(engine):
    with engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar_one()
                for t in ["ref.service", "core.incident", "core.change_request", "core.alert", "staging.incident_events"]}


def test_pipeline_runs_and_rerun_does_not_duplicate(engine):
    _, status = pipeline.run("2016-05-31 15:00", engine=engine)
    assert status == "success"
    first = counts(engine)
    assert first == {"ref.service": 2, "core.incident": 3, "core.change_request": 1, "core.alert": 1,
                     "staging.incident_events": 4}
    pipeline.run("2016-05-31 15:00", engine=engine)
    assert counts(engine) == first


def test_integrity_checks_pass(engine):
    with engine.connect() as conn:
        latest = conn.execute(text("SELECT MAX(run_id) FROM ops.integrity_check")).scalar_one()
        bad = conn.execute(text("SELECT COUNT(*) FROM ops.integrity_check WHERE run_id = :r AND violations > 0"),
                           {"r": latest}).scalar_one()
    assert bad == 0


def test_marts_reflect_rules(engine):
    with engine.connect() as conn:
        health = dict(conn.execute(text("SELECT service_id, health_status FROM mart.service_health")).all())
        top = conn.execute(text("SELECT item_id FROM mart.attention_queue ORDER BY queue_rank LIMIT 1")).scalar_one()
        inc = conn.execute(text("SELECT resolution_hours, sla_status FROM core.incident WHERE incident_number='INC2'")).one()
    assert health == {"S1": "Disrupted", "S2": "Healthy"}
    assert top in ("INC1", "A1")
    assert float(inc.resolution_hours) == 3.0 and inc.sla_status == "Met"


def test_failed_source_keeps_last_data_and_marks_unknown(engine):
    _, status = pipeline.run("2016-05-31 15:00", fail_sources=["alerts"], engine=engine)
    assert status == "partial"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM core.alert")).scalar_one() == 1
        fresh = conn.execute(text("SELECT freshness_status FROM mart.source_freshness WHERE source_name='alerts'")).scalar_one()
        s2 = conn.execute(text("SELECT health_status FROM mart.service_health WHERE service_id='S2'")).scalar_one()
    assert fresh == "failed"
    assert s2 == "Unknown"  # previously Healthy; no longer confirmable


def test_foreign_keys_reject_unknown_service(engine):
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO ref.category_service_map VALUES ('Category X', 'NOPE')"))
