-- OpsLens database schema. Safe to run repeatedly.
--   staging : raw-ish extracts, replaced on every run
--   ref     : service reference data
--   core    : integrated, validated records (upserted on natural keys)
--   ops     : pipeline runs, source loads, validation issues
--   mart    : derived outputs for Power BI (rebuilt on every run)

CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS ref;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS mart;

-- Incident events visible at the as-of time, one row per source event (the
-- source columns in file order plus the parsed priority/impact/urgency levels).
CREATE TABLE IF NOT EXISTS staging.incident_events (
  event_id                BIGSERIAL PRIMARY KEY,
  number                  TEXT NOT NULL,
  incident_state          TEXT,
  active                  BOOLEAN,
  reassignment_count      INTEGER,
  reopen_count            INTEGER,
  sys_mod_count           INTEGER,
  made_sla                BOOLEAN,
  caller_id               TEXT,
  opened_by               TEXT,
  opened_at               TIMESTAMP NOT NULL,
  sys_created_by          TEXT,
  sys_created_at          TIMESTAMP,
  sys_updated_by          TEXT,
  sys_updated_at          TIMESTAMP NOT NULL,
  contact_type            TEXT,
  location                TEXT,
  category                TEXT,
  subcategory             TEXT,
  u_symptom               TEXT,
  cmdb_ci                 TEXT,
  impact                  TEXT,
  urgency                 TEXT,
  priority                TEXT,
  assignment_group        TEXT,
  assigned_to             TEXT,
  knowledge               BOOLEAN,
  u_priority_confirmation BOOLEAN,
  notify                  TEXT,
  problem_id              TEXT,
  rfc                     TEXT,
  vendor                  TEXT,
  caused_by               TEXT,
  closed_code             TEXT,
  resolved_by             TEXT,
  resolved_at             TIMESTAMP,
  closed_at               TIMESTAMP,
  impact_level            SMALLINT,
  urgency_level           SMALLINT,
  priority_level          SMALLINT,
  CONSTRAINT uq_incident_event UNIQUE (number, sys_updated_at, sys_mod_count)
);

-- ---------------------------------------------------------------- reference
CREATE TABLE IF NOT EXISTS ref.service (
  service_id          VARCHAR(10) PRIMARY KEY,
  service_name        VARCHAR(100) NOT NULL UNIQUE,
  criticality         SMALLINT NOT NULL CHECK (criticality BETWEEN 1 AND 3),
  criticality_label   VARCHAR(20) NOT NULL,
  owner_team          VARCHAR(100) NOT NULL,
  monitoring_enabled  BOOLEAN NOT NULL,
  description         TEXT
);

-- The incident log has no service field, so incidents are attributed to a
-- service through their category. This mapping is an assumption (synthetic).
CREATE TABLE IF NOT EXISTS ref.category_service_map (
  category    VARCHAR(100) PRIMARY KEY,
  service_id  VARCHAR(10) NOT NULL REFERENCES ref.service (service_id)
);

-- --------------------------------------------------------------------- core
CREATE TABLE IF NOT EXISTS core.incident (
  incident_number        VARCHAR(30) PRIMARY KEY,
  opened_at              TIMESTAMP NOT NULL,
  resolved_at            TIMESTAMP,
  closed_at              TIMESTAMP,
  last_updated_at        TIMESTAMP NOT NULL,
  current_state          VARCHAR(50) NOT NULL,
  state_group            VARCHAR(20) NOT NULL,
  is_open                BOOLEAN NOT NULL,
  priority               VARCHAR(50),
  priority_level         SMALLINT,
  impact                 VARCHAR(50),
  urgency                VARCHAR(50),
  category               VARCHAR(100),
  subcategory            VARCHAR(100),
  contact_type           VARCHAR(50),
  assignment_group       VARCHAR(100),
  assigned_to            VARCHAR(100),
  ownership_status       VARCHAR(30) NOT NULL,
  service_id             VARCHAR(10) REFERENCES ref.service (service_id),
  service_mapping        VARCHAR(20) NOT NULL,
  made_sla_source        BOOLEAN,
  sla_basis              VARCHAR(30) NOT NULL,
  sla_target_hours       NUMERIC(8, 2),
  sla_due_at             TIMESTAMP,
  sla_status             VARCHAR(20) NOT NULL,
  resolution_hours       NUMERIC(10, 2),
  age_hours              NUMERIC(10, 2),
  hours_since_update     NUMERIC(10, 2),
  event_count            INTEGER NOT NULL,
  reassignment_count     INTEGER,
  reopen_count           INTEGER,
  assignment_group_count INTEGER,
  quality_flags          TEXT,
  CHECK (resolved_at IS NULL OR resolved_at >= opened_at)
);

CREATE INDEX IF NOT EXISTS idx_incident_service ON core.incident (service_id);
CREATE INDEX IF NOT EXISTS idx_incident_open ON core.incident (is_open);
CREATE INDEX IF NOT EXISTS idx_incident_opened_at ON core.incident (opened_at);

CREATE TABLE IF NOT EXISTS core.change_request (
  change_id           VARCHAR(20) PRIMARY KEY,
  short_description   VARCHAR(200) NOT NULL,
  change_type         VARCHAR(20) NOT NULL CHECK (change_type IN ('standard', 'normal', 'emergency')),
  risk_level          VARCHAR(10) NOT NULL CHECK (risk_level IN ('low', 'medium', 'high')),
  service_id          VARCHAR(10) NOT NULL REFERENCES ref.service (service_id),
  change_owner        VARCHAR(100) NOT NULL,
  assignment_group    VARCHAR(100),
  planned_start       TIMESTAMP NOT NULL,
  planned_end         TIMESTAMP NOT NULL,
  actual_start        TIMESTAMP,
  actual_end          TIMESTAMP,
  status              VARCHAR(20) NOT NULL
                      CHECK (status IN ('scheduled', 'in_progress', 'completed', 'failed', 'cancelled')),
  implementation_outcome VARCHAR(30),
  updated_at          TIMESTAMP NOT NULL,
  is_synthetic        BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (planned_end > planned_start)
);

CREATE INDEX IF NOT EXISTS idx_change_service ON core.change_request (service_id);

CREATE TABLE IF NOT EXISTS core.alert (
  alert_id                VARCHAR(20) PRIMARY KEY,
  alert_source            VARCHAR(50) NOT NULL,
  service_id              VARCHAR(10) NOT NULL REFERENCES ref.service (service_id),
  resource_name           VARCHAR(100) NOT NULL,
  alert_name              VARCHAR(200) NOT NULL,
  severity                VARCHAR(10) NOT NULL CHECK (severity IN ('critical', 'warning')),
  first_detected_at       TIMESTAMP NOT NULL,
  last_detected_at        TIMESTAMP NOT NULL,
  occurrence_count        INTEGER NOT NULL,
  status                  VARCHAR(10) NOT NULL CHECK (status IN ('open', 'resolved')),
  resolved_at             TIMESTAMP,
  acknowledged            BOOLEAN NOT NULL,
  acknowledged_at         TIMESTAMP,
  acknowledged_by         VARCHAR(100),
  related_incident_number VARCHAR(30) REFERENCES core.incident (incident_number),
  is_synthetic            BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (last_detected_at >= first_detected_at)
);

CREATE INDEX IF NOT EXISTS idx_alert_service ON core.alert (service_id);

-- ---------------------------------------------------------------------- ops
CREATE TABLE IF NOT EXISTS ops.pipeline_run (
  run_id       SERIAL PRIMARY KEY,
  started_at   TIMESTAMP NOT NULL,
  finished_at  TIMESTAMP,
  as_of        TIMESTAMP NOT NULL,
  status       VARCHAR(20) NOT NULL,
  message      TEXT
);

-- One row per source per run. Timestamps here are retrieval times (when the
-- pipeline ran), never source-event times - those are min/max_event_at.
CREATE TABLE IF NOT EXISTS ops.source_load (
  run_id          INTEGER NOT NULL REFERENCES ops.pipeline_run (run_id),
  source_name     VARCHAR(30) NOT NULL,
  status          VARCHAR(10) NOT NULL CHECK (status IN ('success', 'failed')),
  extracted_at    TIMESTAMP,
  loaded_at       TIMESTAMP,
  rows_read       INTEGER,
  rows_loaded     INTEGER,
  rows_rejected   INTEGER,
  warnings        INTEGER,
  min_event_at    TIMESTAMP,
  max_event_at    TIMESTAMP,
  message         TEXT,
  PRIMARY KEY (run_id, source_name)
);

CREATE TABLE IF NOT EXISTS ops.validation_issue (
  issue_id     BIGSERIAL PRIMARY KEY,
  run_id       INTEGER NOT NULL REFERENCES ops.pipeline_run (run_id),
  source_name  VARCHAR(30) NOT NULL,
  record_key   VARCHAR(100),
  rule         VARCHAR(60) NOT NULL,
  action       VARCHAR(10) NOT NULL CHECK (action IN ('rejected', 'fixed', 'flagged')),
  detail       TEXT
);

CREATE TABLE IF NOT EXISTS ops.integrity_check (
  run_id      INTEGER NOT NULL REFERENCES ops.pipeline_run (run_id),
  check_name  VARCHAR(80) NOT NULL,
  violations  INTEGER NOT NULL,
  PRIMARY KEY (run_id, check_name)
);

-- --------------------------------------------------------------------- mart
CREATE TABLE IF NOT EXISTS mart.source_freshness (
  source_name           VARCHAR(30) PRIMARY KEY,
  as_of                 TIMESTAMP NOT NULL,
  last_attempt_status   VARCHAR(10),
  last_attempt_at       TIMESTAMP,
  last_success_at       TIMESTAMP,
  record_count          INTEGER,
  min_event_at          TIMESTAMP,
  max_event_at          TIMESTAMP,
  hours_behind_as_of    NUMERIC(10, 2),
  freshness_limit_hours NUMERIC(10, 2),
  freshness_status      VARCHAR(10) NOT NULL,
  validation_issues     INTEGER,
  note                  TEXT
);

CREATE TABLE IF NOT EXISTS mart.service_health (
  service_id               VARCHAR(10) PRIMARY KEY REFERENCES ref.service (service_id),
  as_of                    TIMESTAMP NOT NULL,
  health_status            VARCHAR(12) NOT NULL
                           CHECK (health_status IN ('Healthy', 'Degraded', 'Disrupted', 'Maintenance', 'Unknown')),
  rule_id                  VARCHAR(10) NOT NULL,
  reason                   TEXT NOT NULL,
  evidence                 TEXT,
  conflicts                TEXT,
  open_incidents           INTEGER NOT NULL,
  recent_p1_incidents      INTEGER NOT NULL,
  recent_p2_incidents      INTEGER NOT NULL,
  open_critical_alerts     INTEGER NOT NULL,
  open_warning_alerts      INTEGER NOT NULL,
  changes_in_progress      INTEGER NOT NULL,
  monitoring_signal        VARCHAR(20) NOT NULL,
  incident_signal          VARCHAR(20) NOT NULL
);

-- Latest finished run, used for "last refresh" information in Power BI
CREATE OR REPLACE VIEW mart.latest_run AS
SELECT run_id, started_at, finished_at, as_of, status, message
FROM ops.pipeline_run
WHERE finished_at IS NOT NULL
ORDER BY run_id DESC
LIMIT 1;

CREATE TABLE IF NOT EXISTS mart.attention_queue (
  queue_rank        INTEGER PRIMARY KEY,
  as_of             TIMESTAMP NOT NULL,
  item_type         VARCHAR(20) NOT NULL,
  item_id           VARCHAR(30) NOT NULL,
  issue             TEXT NOT NULL,
  service_id        VARCHAR(10) REFERENCES ref.service (service_id),
  severity          VARCHAR(20),
  current_status    VARCHAR(50),
  responsible_team  VARCHAR(100),
  score             INTEGER NOT NULL,
  reasons           TEXT NOT NULL,
  suggested_action  TEXT NOT NULL,
  age_hours         NUMERIC(10, 2)
);
