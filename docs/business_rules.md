# Business rules

All thresholds live in `opslens/config.py` and `opslens/attention.py`.

## 1. Point-in-time replay (`as_of`)

The UCI incident log is a finished history: every one of its 24,918 incidents ends `Closed`.
To get a realistic "current" picture, the pipeline replays the log to `as_of`
(default `2016-05-31 15:00`, set with `OPSLENS_AS_OF` or `--as-of`):

- only events with `sys_updated_at <= as_of` are used;
- an incident's state is its latest event at `as_of`;
- **`resolved_at` / `closed_at` are only trusted when the incident has reached that state by `as_of`.**
  The source carries the *final* `closed_at` on every event (100% of open-state events) and a future
  `resolved_at` on 95% of them, so using them naively leaks the future into the snapshot.

The synthetic change and alert feeds represent a single export taken at the default `as_of`.

## 2. Incidents

| Field | Rule |
|---|---|
| Open | state in New, Active, Awaiting * - or state unknown (kept visible rather than hidden) |
| State group | New / In Progress (Active) / On Hold (Awaiting *) / Resolved / Closed |
| Resolution hours | `resolved_at - opened_at` in elapsed hours; null when `resolved_at` is missing (flagged) |
| SLA - resolved incidents | the source system's `made_sla` flag (`Met` / `Missed`) |
| SLA - open incidents | reference targets **(assumption)**: P1 4h, P2 8h, P3 72h, P4 120h. `Breached` when age > target, `Due soon` at >= 75% of target |
| Ownership | No assignment group / No individual assignee / Assigned |
| Service | via `ref.category_service_map` (synthetic mapping); otherwise `unmapped` |

Why two SLA bases: `made_sla` is almost never `false` while an incident is still open (the source
evaluates it at resolution), and no single resolution-time cutoff reproduces it, so the source's
SLA definitions cannot be recovered. The `sla_basis` column records which basis each row uses.

## 3. Service health

Rules are evaluated in order; the first match wins (`opslens/health.py`).

| Rule | Status | Condition |
|---|---|---|
| H1 | Disrupted | open P1 incident opened in the last 72h |
| H2 | Disrupted | open critical alert and no change in progress |
| H3 | Maintenance | a change has status `in_progress` |
| H4 | Degraded | open warning alert, or open P2 incident opened in the last 72h |
| H5 | Unknown | none of the above, but monitoring or incident data is missing, not mapped, stale or failed |
| H6 | Healthy | monitoring and incident data are both present and fresh, and nothing is open |

Principles:

- **Missing data is never Healthy.** A service with no monitoring (SVC05) or no incident mapping (SVC10)
  cannot reach H6. When a feed fails or goes stale, services without problem evidence drop to Unknown.
- **Maintenance vs disruption.** A critical alert during a change is Maintenance (H3) with a conflict note;
  a P1 incident during a change stays Disrupted (H1).
- **No causation.** When a change and a P1 incident overlap, the conflict note says that overlap alone does
  not show the change caused it. Changes and incidents are never joined.
- **Conflicts are listed, not hidden**: P1 with no active alerts, critical alert with no incident,
  alert during a change, stale/failed source data.
- Old open incidents (older than 72h) do not drive health - they are backlog and appear in the attention queue.
- Availability % is not calculated: there is no reliable availability data.

## 4. Data freshness

| Status | Meaning |
|---|---|
| missing | the source has never loaded successfully |
| failed | the latest extraction failed; data from the last successful load is still shown |
| stale | newest *source event* is older than the limit (incidents 4h, alerts 2h, changes 72h) |
| fresh | otherwise |

`last_success_at` / `last_attempt_at` are **retrieval** times (wall clock of the pipeline run).
`min_event_at` / `max_event_at` are **event** times from inside the data. Freshness compares event time with `as_of`.

## 5. Attention queue (advisory)

Each open incident, open alert, problem change and non-fresh source collects points:

| Reason | Points |
|---|---|
| P1 / P2 / P3 incident | 50 / 30 / 10 |
| incident opened in last 24h | 20 |
| critical / warning alert | 50 / 15 |
| high / medium criticality service | 20 / 10 |
| SLA target breached / due soon | 25 / 15 |
| no assignment group / no individual assignee | 20 / 10 |
| incident not updated for 72h+ | 5 |
| alert unacknowledged for more than 30 min | 30 |
| critical alert with no linked incident | 10 |
| change still in progress after its planned end | 30 |
| failed change in the last 72h | 40 |
| data source failed or missing / stale | 90 / 80 |

Items scoring 50 or more are listed, highest first; ties go to the newer item. The suggested
action comes from the first matching reason in a fixed priority list (`ACTIONS` in `attention.py`).
The queue never updates tickets, acknowledges alerts, approves changes or triggers remediation.
