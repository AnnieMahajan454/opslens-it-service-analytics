# Architecture

```
 data/raw/incident_event_log.csv  (UCI, real, anonymised)
 data/reference/*.csv             (service catalogue + category map, synthetic)
 data/synthetic/*.csv             (changes + alerts, synthetic)
            |
            v
 opslens/pipeline.py  -- one transaction per source; a failing source is logged, the others continue
   extract -> clean/validate (incidents.py, sources.py) -> load (upsert on natural keys)
            |
            v
 PostgreSQL
   staging.incident_events   event history visible at as_of (truncate + reload)
   ref.service, ref.category_service_map
   core.incident, core.change_request, core.alert      (PK + FK constraints)
   ops.pipeline_run, ops.source_load, ops.validation_issue, ops.integrity_check
   mart.source_freshness, mart.service_health, mart.attention_queue, mart.latest_run (view)
            |
            v
 powerbi/OpsLens.pbip  (Import mode, PostgreSQL connector, TMDL model, PBIR report)
```

## Run order

1. `sql/schema.sql` (idempotent) is applied.
2. Sources load in dependency order: services -> category_map -> incidents -> changes -> alerts.
3. Marts are rebuilt from whatever is currently in `core` (last successful data per source).
4. `sql/integrity_checks.sql` runs; results are stored in `ops.integrity_check`.
5. The run is marked `success`, `partial` (a source or check failed) or `failed`.

## Design decisions

- **Upsert, not append.** Core tables are written with `INSERT ... ON CONFLICT DO UPDATE` keyed on the
  natural ID, so rerunning never creates duplicates. Rows that disappear from a source are not deleted;
  `--full-refresh` empties ref/core/mart when that matters (for example after moving `as_of` backwards).
- **Failed source keeps last good data.** Because each source loads in its own transaction, a failure rolls
  back only that source. Freshness then shows it as `failed` and health drops to Unknown where needed.
- **Python for rules, SQL for storage and checks.** Health, queue and SLA logic are plain functions so they can
  be unit-tested without a database.
- **Relationships that cannot be established are not forced.** Incidents have no service field
  (`cmdb_ci` is 99.7% empty) - the category map is an explicit, documented assumption.
  Alerts link to incidents only where the alert record names one. Changes are never linked to incidents.
- **Power BI model:** star-like - `Service` (with health) and `Date` as dimensions; `Incident`, `Change`,
  `Alert`, `Attention Queue` as facts. `Incident[resolved_date]` -> `Date` is inactive and used through
  `USERELATIONSHIP` for "resolved per week".
