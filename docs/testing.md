# Testing

```bash
python -m pytest -q
```

`tests/test_pipeline_db.py` needs PostgreSQL (it creates a separate `<DB_NAME>_test` database and is
skipped if the server is unreachable). The other tests need no database.

| File | Covers |
|---|---|
| test_incidents.py | `"?"` -> null, invalid state fix, duplicate/unusable event rejection, point-in-time state, leaked future `resolved_at` ignored, resolution hours, missing `resolved_at` flag, SLA (source flag vs reference target, due soon, breached), ownership, service mapping |
| test_sources.py | change/alert validation: exact vs conflicting duplicates, time windows, unknown service, missing values, orphan incident link removed but alert kept |
| test_health_freshness.py | every health rule H1-H6, missing data -> Unknown, maintenance vs disruption, no-causation conflict, freshness statuses |
| test_attention.py | additive scoring, threshold, tie-break, alert ranking, failed source near the top |
| test_pipeline_db.py | full pipeline run, **rerun creates no duplicates**, integrity checks = 0, marts match rules, simulated source failure keeps last data and turns a healthy service Unknown, FK rejects unknown service |

## Last recorded results (2026-11-26, Windows 11, Python 3.11.9, PostgreSQL 16 in Docker)

- `pytest`: **26 passed**.
- Full pipeline on the real dataset (`as_of` 2016-05-31 15:00): status `success`, ~45 s;
  141,712 events read, 133,279 visible at `as_of`, 24,560 incidents (1,206 open), 114 changes, 428 alerts loaded;
  all 11 integrity checks 0 violations.
- Rerun: identical row counts in every core table.
- `--fail-source alerts`: run `partial`; alerts freshness `failed`; SVC07/SVC08 Healthy -> Unknown; old alert rows kept.
- `--as-of "2016-06-01 09:00"`: alerts `stale` (18 h behind, limit 2 h); four services Unknown.

## Manual checks

```bash
python -m opslens.pipeline --fail-source alerts    # outage demo
python -m opslens.pipeline --as-of "2016-06-01 09:00"   # staleness demo
python -m opslens.pipeline --full-refresh          # back to the default snapshot
```

## Power BI

Opened in Power BI Desktop 2.160 and refreshed against PostgreSQL. All five pages render with data and their
KPI cards match the database (1,206 active incidents, 21 critical, 980 open breaches, 6 active alerts,
3 services disrupted, SLA compliance 67.1%, MTTR 98.9 h). Export: [OpsLens_dashboard.pdf](OpsLens_dashboard.pdf).
The Service Detail drill-through page has not been checked yet.
