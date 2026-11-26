# OpsLens – IT Service Operations Analytics

An analytics project for an IT Operations Manager. It integrates incident, change and monitoring data in
PostgreSQL, classifies service health with explainable rules, ranks what needs attention first, and
presents it in a Power BI report.

It is a decision-support project built on historical and synthetic data, **not** a live monitoring tool.

## Business problem

An operations manager has to answer three questions quickly: what is broken right now, what should the team
look at first, and can the numbers be trusted? Incident, change and monitoring data usually live in separate
tools. OpsLens brings them together, applies documented rules, and is explicit when data is missing or stale.

## Features

- **Incident management** (real data): lifecycle state, priority, ownership, resolution time, SLA status,
  open / resolved / breached incidents, trends.
- **Change management** (synthetic): standard / normal / emergency changes; scheduled, in-progress,
  completed, failed and cancelled.
- **Monitoring alerts** (synthetic): critical / warning, open / resolved, acknowledged or not, explicit
  incident links.
- **Service health**: Healthy / Degraded / Disrupted / Maintenance / Unknown with the rule, evidence and
  conflicting signals for each service.
- **Operational attention queue**: advisory ranking with a reason and a suggested next action for each item.
- **Data freshness**: retrieval vs event timestamps, record counts, validation issues, stale / failed sources.
- **Repeatable ETL**: validation, duplicate handling, upserts, referential-integrity checks and run logging.

## Technology

Python 3 · pandas · SQLAlchemy · PostgreSQL 16 · SQL · Power BI Desktop (PBIP: TMDL + PBIR) · Power Query (M) · DAX · pytest · Docker (only to run PostgreSQL locally)

## Architecture

```
incident log (UCI CSV) ─┐
service reference CSV ──┼─> opslens.pipeline ─> PostgreSQL ─────────────────────> Power BI (Import)
synthetic changes CSV ──┤   validate / clean     staging · ref · core · ops · mart    6 report pages
synthetic alerts CSV ───┘   upsert / log         health + queue + freshness marts
```

Details: [docs/architecture.md](docs/architecture.md).

## Repository structure

```
opslens/                 pipeline package
  config.py              paths, as-of time, thresholds
  incidents.py           cleaning + point-in-time incident records
  sources.py             reference data, change and alert validation
  validation.py          issue log, duplicate handling
  freshness.py  health.py  attention.py
  pipeline.py            orchestration / CLI
  db.py                  engine, upsert
sql/
  schema.sql             all schemas and tables
  integrity_checks.sql   run after every load
  analysis_queries.sql   ad-hoc analysis queries
data/reference/          service catalogue, category->service map (synthetic)
data/synthetic/          change requests, monitoring alerts (synthetic, generated)
data/raw/                UCI incident log (downloaded, not committed)
scripts/                 download_dataset.py, generate_synthetic_data.py
powerbi/OpsLens.pbip     Power BI project (semantic model + report)
tests/                   pytest suite
docs/                    architecture, data dictionary, business rules, testing
```

## Dataset and provenance

| Data | Source | Real? |
|---|---|---|
| Incident event log | UCI ML Repository, *Incident management process enriched event log* (Amaral, Fantinato & Peres, 2018, [doi:10.24432/C57S4H](https://doi.org/10.24432/C57S4H), CC BY 4.0). 141,712 events, 24,918 incidents, 36 columns, anonymised ServiceNow audit data, Feb 2016 – Feb 2017. | Yes |
| Services, category→service map | written for this project | **Synthetic** |
| Change requests (118 rows incl. 4 deliberately invalid) | `scripts/generate_synthetic_data.py`, seed 42 | **Synthetic** |
| Monitoring alerts (432 rows incl. 5 deliberately invalid) | same script | **Synthetic** |

**Point-in-time replay.** Every incident in the log ends `Closed`, so a naive "current" view shows nothing open.
The pipeline replays the log to `as_of` (default 2016-05-31 15:00): at that moment 24,560 incidents exist and
1,206 are open. The source rows also carry each incident's *final* `closed_at`/`resolved_at` on early events,
so those values are only used once the incident has actually reached that state. See
[docs/business_rules.md](docs/business_rules.md).

## Database schema

| Schema | Tables | Purpose |
|---|---|---|
| staging | incident_events | event history visible at `as_of` |
| ref | service, category_service_map | reference data |
| core | incident, change_request, alert | integrated records with PK/FK and CHECK constraints |
| ops | pipeline_run, source_load, validation_issue, integrity_check | run audit and data quality |
| mart | service_health, attention_queue, source_freshness, latest_run (view) | Power BI outputs |

Column-level detail: [docs/data_dictionary.md](docs/data_dictionary.md).

## ETL workflow

1. Apply `sql/schema.sql` (idempotent).
2. For each source, in its own transaction: extract → validate (reject / fix / flag, every case logged
   to `ops.validation_issue`) → upsert into `core` on the natural key.
   A failing source is recorded as `failed`; the others still load and its last good data is kept.
3. Rebuild marts: freshness → service health → attention queue.
4. Run `sql/integrity_checks.sql` (11 checks) and store the results.
5. Mark the run `success`, `partial` or `failed`; log to console and `logs/pipeline.log`.

## Service-health rules (summary)

| Rule | Status | Condition |
|---|---|---|
| H1 | Disrupted | open P1 incident opened in the last 72h |
| H2 | Disrupted | open critical alert, no change in progress |
| H3 | Maintenance | change in progress |
| H4 | Degraded | open warning alert or recent P2 incident |
| H5 | Unknown | no problem found but monitoring/incident data missing or stale |
| H6 | Healthy | both data sources present and fresh, nothing open |

Missing data never produces Healthy. Overlapping changes and incidents are flagged, never presented as cause.

## Attention queue (summary)

Open incidents, open alerts, overrunning/failed changes and unhealthy data sources score points for named
reasons (e.g. P1 = 50, critical alert = 50, unacknowledged > 30 min = 30, SLA breached = 25, no assignment
group = 20). Items with 50+ points are ranked; each shows its reasons and a suggested next action.
It is advisory only. Full table: [docs/business_rules.md](docs/business_rules.md#5-attention-queue-advisory).

## Power BI report

`powerbi/OpsLens.pbip` – Import mode, PostgreSQL connector, parameters `PgServer` / `PgDatabase`.

**Export of all five pages after a refresh: [docs/OpsLens_dashboard.pdf](docs/OpsLens_dashboard.pdf)** (Power BI Desktop 2.160, data as of 2016-05-31 15:00).

| Page | Content |
|---|---|
| Operations Overview | active / critical incidents, open SLA breaches, active alerts, services disrupted, stale sources; top-12 attention queue; health donut; weekly trend; active and recent changes; data as-of and last pipeline run |
| Incident Analysis | priority, lifecycle state, open vs resolved, SLA compliance by priority, MTTR / median, weekly trend, assignment-group table; slicers |
| Change Management | upcoming / in progress / completed / failed, success rate, by type, by service, weekly timeline, schedule table |
| Alert Monitoring | active alerts with first/last detected and related incident, critical vs warning frequency, by service, acknowledged vs not |
| Service Health | counts per status, incident service coverage, health table with rule / evidence / conflicts, data freshness table, full queue |
| Service Detail (drill-through) | one service's classification, open incidents, alerts and changes |

Every measure is defined in [docs/data_dictionary.md](docs/data_dictionary.md#power-bi-measures).

## Setup

Requirements: Python 3.11+, Docker Desktop (or any PostgreSQL 14+), Power BI Desktop (Windows).

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows
pip install -r requirements.txt
copy .env.example .env             # then set DB_PASSWORD
docker compose up -d               # PostgreSQL on localhost:5436
python scripts/download_dataset.py
```

To use an existing PostgreSQL instead of Docker, create an empty database and point `.env` at it.

## Running the pipeline

```bash
python -m opslens.pipeline                          # default snapshot 2016-05-31 15:00
python -m opslens.pipeline --fail-source alerts     # simulate an alert-feed outage
python -m opslens.pipeline --as-of "2016-06-01 09:00"   # later snapshot: alert feed becomes stale
python -m opslens.pipeline --full-refresh           # empty ref/core/mart first (use after moving as_of back)
```

`python scripts/generate_synthetic_data.py` regenerates the synthetic CSVs (deterministic).

## Connecting Power BI

1. Run the pipeline at least once.
2. Open `powerbi/OpsLens.pbip` in Power BI Desktop.
3. If the server differs, *Transform data → Edit parameters*: `PgServer` (default `localhost:5436`), `PgDatabase` (`opslens`).
4. *Refresh*; when asked, choose **Database** credentials and enter `DB_USER` / `DB_PASSWORD` from `.env`.
   Credentials are stored by Desktop on your machine, not in the project files.

## Testing

```bash
python -m pytest -q
```

26 tests (unit + PostgreSQL integration). Last recorded run: 26 passed. Details: [docs/testing.md](docs/testing.md).

## Results at the default snapshot (measured)

1,206 open incidents (21 P1), 980 open incidents past the reference target, SLA compliance 67.08% on incidents
resolved by the snapshot (source flag), mean resolution 98.94 h vs median 17.37 h, 90.8% of incidents mapped to a
service. Health: 3 Disrupted, 3 Degraded, 1 Maintenance, 1 Unknown, 2 Healthy. Attention queue: 708 items.
The change, alert and health figures depend on synthetic data and illustrate the method only.

## Current limitations

- The footer labels on each report page sit slightly clipped at the bottom edge (cosmetic).
- Incidents have no service field; the category→service map is an assumption.
- The source's SLA definitions are unknown; open-incident targets are reference assumptions.
- Resolution times are elapsed hours (no business-hours calendar); source timestamps have no time zone.
- 1,601 resolved/closed incidents have no usable `resolved_at` at the snapshot and are excluded from MTTR.
- The synthetic feeds are a single export at the default `as_of`; earlier `as_of` values do not change their statuses.
- Upserts do not delete rows that vanish from a source; use `--full-refresh`.
- Availability % is not reported – no reliable availability data exists.

## Future improvements

- Load real CMDB data to replace the category→service map.
- Incremental incident loads with a watermark instead of a full re-read.
- Business-hours SLA calculation with pause states.
- Schedule the pipeline and alert on `failed`/`partial` runs.

## Acknowledgements

The project started from an earlier incident-analytics repository,
[ServiceOps Data Pipeline](https://github.com/kalilank/serviceops-data-pipeline) by kalila, which used the
same UCI dataset. OpsLens was rewritten from scratch and contains none of that repository's code or files.

Incident data: Amaral, Fantinato & Peres, UCI Machine Learning Repository, doi:10.24432/C57S4H, CC BY 4.0.
