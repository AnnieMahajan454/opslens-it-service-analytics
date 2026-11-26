import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
INCIDENT_LOG_PATH = DATA_DIR / "raw" / "incident_event_log.csv"
SERVICES_PATH = DATA_DIR / "reference" / "services.csv"
CATEGORY_MAP_PATH = DATA_DIR / "reference" / "category_service_map.csv"
CHANGES_PATH = DATA_DIR / "synthetic" / "change_requests.csv"
ALERTS_PATH = DATA_DIR / "synthetic" / "monitoring_alerts.csv"
LOG_DIR = BASE_DIR / "logs"

# The incident log is a finished history (every incident ends Closed), so the
# pipeline replays it to this moment. See docs/business_rules.md.
DEFAULT_AS_OF = "2016-05-31 15:00"


def get_as_of(value=None):
    return pd.Timestamp(value or os.getenv("OPSLENS_AS_OF") or DEFAULT_AS_OF)


# Reference resolution targets in hours by priority level. These are an
# assumption used only for OPEN incidents - the source system's own SLA
# definitions are not in the dataset (resolved incidents use its made_sla flag).
SLA_TARGET_HOURS = {1: 4, 2: 8, 3: 72, 4: 120}
SLA_DUE_SOON_SHARE = 0.75  # "due soon" once 75% of the target has elapsed

# A source is stale when its newest event is older than this at the as-of time.
FRESHNESS_LIMIT_HOURS = {
    "incidents": 4,
    "alerts": 2,
    "changes": 72,
}

# Only incidents opened within this window count towards service health;
# older open tickets are backlog and are surfaced in the attention queue instead.
HEALTH_INCIDENT_WINDOW_HOURS = 72

# An alert left unacknowledged longer than this is flagged in the queue.
ALERT_ACK_LIMIT_MINUTES = 30
