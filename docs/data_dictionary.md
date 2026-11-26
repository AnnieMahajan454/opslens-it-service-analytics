# Data dictionary

Full column types are in `sql/schema.sql`. Synthetic tables carry `is_synthetic = true`.

## ref.service (synthetic)
`service_id` PK, `service_name`, `criticality` (1 High, 2 Medium, 3 Low), `owner_team`,
`monitoring_enabled` (SVC05 has none), `description`.

## ref.category_service_map (synthetic assumption)
`category` PK -> `service_id` FK. 16 of the 52 incident categories are mapped; the rest stay `unmapped`.

## core.incident (real data, one row per incident at `as_of`)
| Column | Meaning |
|---|---|
| incident_number | PK, from source `number` |
| opened_at / resolved_at / closed_at | timestamps; resolved/closed only if reached by `as_of` |
| last_updated_at | latest `sys_updated_at` at or before `as_of` |
| current_state, state_group, is_open | lifecycle at `as_of` |
| priority, priority_level, impact, urgency | from source (`"1 - Critical"` -> 1) |
| category, subcategory, contact_type | from source (anonymised) |
| assignment_group, assigned_to, ownership_status | ownership at `as_of` |
| service_id, service_mapping | FK to ref.service via category map, or `unmapped` |
| made_sla_source | source flag at the latest event |
| sla_basis, sla_target_hours, sla_due_at, sla_status | see business_rules.md |
| resolution_hours, age_hours, hours_since_update | elapsed hours |
| event_count, reassignment_count, reopen_count, assignment_group_count | lifecycle counts |
| quality_flags | e.g. `missing_resolved_at`, `unknown_state` |

## core.change_request (synthetic)
`change_id` PK, `short_description`, `change_type` (standard/normal/emergency), `risk_level`,
`service_id` FK, `change_owner`, `assignment_group`, `planned_start/end`, `actual_start/end`,
`status` (scheduled/in_progress/completed/failed/cancelled), `implementation_outcome`, `updated_at`.

## core.alert (synthetic)
`alert_id` PK, `alert_source`, `service_id` FK, `resource_name`, `alert_name`, `severity` (critical/warning),
`first_detected_at`, `last_detected_at`, `occurrence_count`, `status` (open/resolved), `resolved_at`,
`acknowledged`, `acknowledged_at`, `acknowledged_by`, `related_incident_number` (FK, only when stated on the alert).

## ops
- `pipeline_run`: one row per run (`as_of`, status, message).
- `source_load`: per run and source - status, retrieval times, rows read/loaded/rejected, warnings, min/max event time.
- `validation_issue`: every rejected, fixed or flagged record with the rule name.
- `integrity_check`: violation count per check per run.

## mart
- `source_freshness`, `service_health`, `attention_queue`: rebuilt every run (see business_rules.md).
- `latest_run` (view): newest finished run.

## Power BI measures
| Measure | Definition |
|---|---|
| Active Incidents | incidents with `is_open = true` |
| Critical Active Incidents | active with priority 1 |
| Open SLA Breaches | active with `sla_status = "Breached"` (reference target) |
| SLA Compliance % | `Met / (Met + Missed)` over resolved incidents (source flag) |
| MTTR (hours) | average `resolution_hours`; incidents without `resolved_at` excluded |
| Median Resolution (hours) | median `resolution_hours` |
| Incidents Resolved by Date | resolved incidents via the inactive `resolved_date` relationship |
| Unassigned Active Incidents | active with `ownership_status <> "Assigned"` |
| Incident Service Coverage % | share of incidents with a mapped service |
| Active / Critical / Unacknowledged Active Alerts | `status = "open"` (+ severity / acknowledged filters) |
| Acknowledgement Rate % | acknowledged alerts / all alerts |
| Alerts Linked to Incident | alerts with `related_incident_number` |
| Upcoming / In Progress / Completed / Failed Changes | count by `status` |
| Change Success Rate % | completed / (completed + failed) |
| Services Disrupted / Degraded / ... | count of services by `health_status` |
| Sources Not Fresh | sources whose `freshness_status <> "fresh"` |
| Attention Items | rows in the attention queue |
