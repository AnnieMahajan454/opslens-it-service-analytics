"""Data-freshness status per source.

Two different clocks are involved and are kept apart:
  * retrieval time  - when the pipeline extracted/loaded the source (wall clock)
  * event time      - the newest timestamp inside the source data
Freshness compares the newest *event* time with the as-of time.
"""
import pandas as pd

from opslens.config import FRESHNESS_LIMIT_HOURS


def freshness_status(last_attempt_status, has_success, max_event_at, as_of, limit_hours):
    """Return (status, hours_behind, note). Status is one of
    missing / failed / stale / fresh, checked in that order."""
    hours_behind = None
    if max_event_at is not None and not pd.isna(max_event_at):
        hours_behind = round((as_of - pd.Timestamp(max_event_at)).total_seconds() / 3600, 2)

    if not has_success:
        return "missing", hours_behind, "never loaded successfully - no data available"
    if last_attempt_status == "failed":
        return "failed", hours_behind, "latest extraction failed - showing data from the last successful load"
    if limit_hours is not None and (hours_behind is None or hours_behind > limit_hours):
        return "stale", hours_behind, f"newest record is older than the {limit_hours}h limit"
    if hours_behind is not None and hours_behind < 0:
        return "fresh", hours_behind, "source contains records after the as-of time"
    return "fresh", hours_behind, None


def build_freshness(loads, as_of, issue_counts):
    """`loads` has one row per source with its latest attempt and latest success."""
    rows = []
    for load in loads.itertuples(index=False):
        limit = FRESHNESS_LIMIT_HOURS.get(load.source_name)
        has_success = not pd.isna(load.last_success_at)
        status, behind, note = freshness_status(load.last_attempt_status, has_success, load.max_event_at, as_of, limit)
        rows.append({
            "source_name": load.source_name,
            "as_of": as_of,
            "last_attempt_status": load.last_attempt_status,
            "last_attempt_at": load.last_attempt_at,
            "last_success_at": load.last_success_at,
            "record_count": load.record_count,
            "min_event_at": load.min_event_at,
            "max_event_at": load.max_event_at,
            "hours_behind_as_of": behind,
            "freshness_limit_hours": limit,
            "freshness_status": status,
            "validation_issues": issue_counts.get(load.source_name, 0),
            "note": note,
        })
    return pd.DataFrame(rows)
