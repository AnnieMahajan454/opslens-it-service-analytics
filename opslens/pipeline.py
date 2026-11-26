"""Run the OpsLens ETL pipeline.

    python -m opslens.pipeline                      # normal run
    python -m opslens.pipeline --fail-source alerts # simulate an alert-feed outage
    python -m opslens.pipeline --as-of "2016-06-02 09:00"
    python -m opslens.pipeline --full-refresh       # empty ref/core/mart tables first
"""
import argparse
import logging
from datetime import datetime

import pandas as pd
from sqlalchemy import text

from opslens import config
from opslens.attention import build_attention_queue
from opslens.db import get_engine, run_sql_file, upsert
from opslens.freshness import build_freshness
from opslens.health import build_service_health, gather_signals
from opslens.incidents import build_incidents, clean_events, read_event_log
from opslens.sources import prepare_alerts, prepare_category_map, prepare_changes, prepare_services, read_csv
from opslens.validation import Issues

log = logging.getLogger("opslens")

SOURCE_NAMES = ["services", "category_map", "incidents", "changes", "alerts"]

INCIDENT_COLUMNS = [
    "incident_number", "opened_at", "resolved_at", "closed_at", "last_updated_at", "current_state", "state_group",
    "is_open", "priority", "priority_level", "impact", "urgency", "category", "subcategory", "contact_type",
    "assignment_group", "assigned_to", "ownership_status", "service_id", "service_mapping", "made_sla_source",
    "sla_basis", "sla_target_hours", "sla_due_at", "sla_status", "resolution_hours", "age_hours",
    "hours_since_update", "event_count", "reassignment_count", "reopen_count", "assignment_group_count",
    "quality_flags",
]
CHANGE_COLUMNS = [
    "change_id", "short_description", "change_type", "risk_level", "service_id", "change_owner", "assignment_group",
    "planned_start", "planned_end", "actual_start", "actual_end", "status", "implementation_outcome", "updated_at",
    "is_synthetic",
]
ALERT_COLUMNS = [
    "alert_id", "alert_source", "service_id", "resource_name", "alert_name", "severity", "first_detected_at",
    "last_detected_at", "occurrence_count", "status", "resolved_at", "acknowledged", "acknowledged_at",
    "acknowledged_by", "related_incident_number", "is_synthetic",
]
SERVICE_COLUMNS = ["service_id", "service_name", "criticality", "criticality_label", "owner_team",
                   "monitoring_enabled", "description"]


class SourceUnavailable(Exception):
    pass


def now():
    return datetime.now().replace(microsecond=0)


def read_column(conn, sql):
    return set(conn.execute(text(sql)).scalars())


# ------------------------------------------------------------------ loaders
# Each loader extracts, validates and loads one source inside one transaction
# and returns counts plus the min/max source-event timestamps.

def load_services(engine, as_of, issues):
    raw = read_csv(config.SERVICES_PATH)
    df = prepare_services(raw, issues)
    with engine.begin() as conn:
        loaded = upsert(conn, df[SERVICE_COLUMNS], "ref.service", ["service_id"])
    return {"rows_read": len(raw), "rows_loaded": loaded}


def load_category_map(engine, as_of, issues):
    raw = read_csv(config.CATEGORY_MAP_PATH)
    with engine.begin() as conn:
        known = read_column(conn, "SELECT service_id FROM ref.service")
        df = prepare_category_map(raw, known, issues)
        loaded = upsert(conn, df[["category", "service_id"]], "ref.category_service_map", ["category"])
    return {"rows_read": len(raw), "rows_loaded": loaded}


def load_incidents(engine, as_of, issues):
    if not config.INCIDENT_LOG_PATH.exists():
        raise SourceUnavailable(f"{config.INCIDENT_LOG_PATH} not found - run scripts/download_dataset.py")
    raw = read_event_log(config.INCIDENT_LOG_PATH)
    events = clean_events(raw, issues)
    visible = events[events["sys_updated_at"] <= as_of]

    with engine.begin() as conn:
        category_map = dict(conn.execute(text("SELECT category, service_id FROM ref.category_service_map")).all())
        incidents = build_incidents(events, as_of, category_map, issues)

        conn.execute(text("TRUNCATE TABLE staging.incident_events RESTART IDENTITY"))
        visible.to_sql("incident_events", conn, schema="staging", if_exists="append", index=False, chunksize=5000)
        loaded = upsert(conn, incidents[INCIDENT_COLUMNS], "core.incident", ["incident_number"])

    log.info("incidents: %s events read, %s visible at as-of, %s incidents (%s open)",
             f"{len(raw):,}", f"{len(visible):,}", f"{len(incidents):,}", f"{int(incidents['is_open'].sum()):,}")
    return {"rows_read": len(raw), "rows_loaded": loaded,
            "min_event_at": visible["sys_updated_at"].min(), "max_event_at": visible["sys_updated_at"].max()}


def load_changes(engine, as_of, issues):
    if not config.CHANGES_PATH.exists():
        raise SourceUnavailable(f"{config.CHANGES_PATH} not found")
    raw = read_csv(config.CHANGES_PATH)
    with engine.begin() as conn:
        known = read_column(conn, "SELECT service_id FROM ref.service")
        df = prepare_changes(raw, known, issues)
        loaded = upsert(conn, df[CHANGE_COLUMNS], "core.change_request", ["change_id"])
    return {"rows_read": len(raw), "rows_loaded": loaded,
            "min_event_at": df["updated_at"].min(), "max_event_at": df["updated_at"].max()}


def load_alerts(engine, as_of, issues):
    if not config.ALERTS_PATH.exists():
        raise SourceUnavailable(f"{config.ALERTS_PATH} not found")
    raw = read_csv(config.ALERTS_PATH)
    with engine.begin() as conn:
        services = read_column(conn, "SELECT service_id FROM ref.service")
        incidents = read_column(conn, "SELECT incident_number FROM core.incident")
        df = prepare_alerts(raw, services, incidents, issues)
        loaded = upsert(conn, df[ALERT_COLUMNS], "core.alert", ["alert_id"])
    return {"rows_read": len(raw), "rows_loaded": loaded,
            "min_event_at": df["first_detected_at"].min(), "max_event_at": df["last_detected_at"].max()}


LOADERS = {
    "services": load_services,
    "category_map": load_category_map,
    "incidents": load_incidents,
    "changes": load_changes,
    "alerts": load_alerts,
}


def run_source(engine, run_id, name, as_of, simulate_failure=False):
    issues = Issues(name)
    record = {"run_id": run_id, "source_name": name, "extracted_at": now(), "rows_read": None,
              "rows_loaded": None, "min_event_at": None, "max_event_at": None, "message": None}
    try:
        if simulate_failure:
            raise SourceUnavailable(f"simulated outage of '{name}' (--fail-source)")
        result = LOADERS[name](engine, as_of, issues)
        record.update(result)
        record.update(status="success", loaded_at=now())
        log.info("%-12s loaded %s rows, %s rejected, %s warnings", name, result["rows_loaded"],
                 issues.count("rejected"), issues.count() - issues.count("rejected"))
    except Exception as exc:  # one broken source must not stop the others
        log.error("%-12s FAILED: %s", name, exc, exc_info=not isinstance(exc, SourceUnavailable))
        record.update(status="failed", loaded_at=None, message=str(exc)[:1000])

    record["rows_rejected"] = issues.count("rejected")
    record["warnings"] = issues.count() - record["rows_rejected"]
    with engine.begin() as conn:
        pd.DataFrame([record]).to_sql("source_load", conn, schema="ops", if_exists="append", index=False)
        frame = issues.to_frame()
        if not frame.empty:
            frame.insert(0, "run_id", run_id)
            frame.to_sql("validation_issue", conn, schema="ops", if_exists="append", index=False)
    return record["status"]


# -------------------------------------------------------------------- marts

FRESHNESS_SQL = """
SELECT s.source_name,
       la.status        AS last_attempt_status,
       la.extracted_at  AS last_attempt_at,
       ls.loaded_at     AS last_success_at,
       ls.rows_loaded   AS record_count,
       ls.min_event_at,
       ls.max_event_at
FROM unnest(CAST(:names AS text[])) AS s(source_name)
LEFT JOIN LATERAL (SELECT * FROM ops.source_load l WHERE l.source_name = s.source_name
                   ORDER BY run_id DESC LIMIT 1) la ON TRUE
LEFT JOIN LATERAL (SELECT * FROM ops.source_load l WHERE l.source_name = s.source_name AND l.status = 'success'
                   ORDER BY run_id DESC LIMIT 1) ls ON TRUE
"""


def build_marts(engine, run_id, as_of):
    with engine.connect() as conn:
        loads = pd.read_sql(text(FRESHNESS_SQL), conn, params={"names": SOURCE_NAMES})
        issue_counts = dict(conn.execute(text(
            "SELECT source_name, COUNT(*) FROM ops.validation_issue WHERE run_id = :r GROUP BY source_name"),
            {"r": run_id}).all())
        services = pd.read_sql("SELECT * FROM ref.service ORDER BY service_id", conn)
        mapped = read_column(conn, "SELECT DISTINCT service_id FROM ref.category_service_map")
        incidents = pd.read_sql("SELECT * FROM core.incident", conn)
        alerts = pd.read_sql("SELECT * FROM core.alert", conn)
        changes = pd.read_sql("SELECT * FROM core.change_request", conn)

    freshness = build_freshness(loads, as_of, issue_counts)
    signals = gather_signals(services, mapped, incidents, alerts, changes, freshness, as_of)
    health = build_service_health(signals, as_of)
    queue = build_attention_queue(incidents, alerts, changes, services, freshness, as_of)

    with engine.begin() as conn:
        for table, df in [("source_freshness", freshness), ("service_health", health), ("attention_queue", queue)]:
            conn.execute(text(f"DELETE FROM mart.{table}"))
            df.to_sql(table, conn, schema="mart", if_exists="append", index=False)

    log.info("freshness: %s", ", ".join(f"{r.source_name}={r.freshness_status}" for r in freshness.itertuples()))
    log.info("health: %s", health["health_status"].value_counts().to_dict())
    log.info("attention queue: %s items", len(queue))


def run_integrity_checks(engine, run_id):
    sql = (config.BASE_DIR / "sql" / "integrity_checks.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        checks = pd.read_sql(text(sql), conn)
        checks.insert(0, "run_id", run_id)
        checks.to_sql("integrity_check", conn, schema="ops", if_exists="append", index=False)
    failed = checks[checks["violations"] > 0]
    for row in failed.itertuples():
        log.warning("integrity check failed: %s (%s rows)", row.check_name, row.violations)
    return failed


def full_refresh(engine):
    log.info("full refresh: emptying ref, core and mart tables")
    with engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE mart.attention_queue, mart.service_health, mart.source_freshness, core.alert, "
            "core.change_request, core.incident, ref.category_service_map, ref.service, staging.incident_events"))


def run(as_of=None, fail_sources=(), refresh=False, engine=None):
    engine = engine or get_engine()
    as_of = config.get_as_of(as_of)
    run_sql_file(engine, "sql/schema.sql")
    if refresh:
        full_refresh(engine)

    with engine.begin() as conn:
        run_id = conn.execute(text(
            "INSERT INTO ops.pipeline_run (started_at, as_of, status) VALUES (:s, :a, 'running') RETURNING run_id"),
            {"s": now(), "a": as_of}).scalar_one()
    log.info("run %s started, as-of %s", run_id, as_of)

    statuses = {name: run_source(engine, run_id, name, as_of, name in fail_sources) for name in SOURCE_NAMES}
    failed_sources = [n for n, s in statuses.items() if s == "failed"]

    try:
        build_marts(engine, run_id, as_of)
        failed_checks = run_integrity_checks(engine, run_id)
        status = "partial" if failed_sources or not failed_checks.empty else "success"
        message = None
        if failed_sources:
            message = "failed sources: " + ", ".join(failed_sources)
        if not failed_checks.empty:
            message = ((message + "; ") if message else "") + "integrity checks failed: " + ", ".join(failed_checks["check_name"])
    except Exception as exc:
        log.exception("building marts failed")
        status, message = "failed", str(exc)[:1000]

    with engine.begin() as conn:
        conn.execute(text("UPDATE ops.pipeline_run SET finished_at = :f, status = :s, message = :m WHERE run_id = :r"),
                     {"f": now(), "s": status, "m": message, "r": run_id})
    log.info("run %s finished: %s%s", run_id, status, f" ({message})" if message else "")
    return run_id, status


def setup_logging():
    config.LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(config.LOG_DIR / "pipeline.log", encoding="utf-8")],
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the OpsLens ETL pipeline")
    parser.add_argument("--as-of", help="replay point for the incident log, e.g. '2016-05-31 15:00'")
    parser.add_argument("--fail-source", action="append", default=[], choices=SOURCE_NAMES,
                        help="simulate an outage of this source (repeatable)")
    parser.add_argument("--full-refresh", action="store_true", help="empty ref/core/mart tables before loading")
    args = parser.parse_args(argv)

    setup_logging()
    _, status = run(args.as_of, args.fail_source, args.full_refresh)
    return 0 if status in ("success", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
