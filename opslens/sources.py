"""Reference data and the synthetic change / alert feeds: read, validate, type."""
import pandas as pd

from opslens.validation import Issues, drop_duplicate_keys, reject

CHANGE_TYPES = {"standard", "normal", "emergency"}
RISK_LEVELS = {"low", "medium", "high"}
CHANGE_STATUSES = {"scheduled", "in_progress", "completed", "failed", "cancelled"}
ALERT_SEVERITIES = {"critical", "warning"}


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False).replace({"": pd.NA})


def to_bool(series):
    return series.str.lower().map({"true": True, "false": False}).astype("boolean")


def prepare_services(raw, issues: Issues):
    df = drop_duplicate_keys(raw, "service_id", issues)
    df = reject(df, df["service_name"].isna(), issues, "service_id", "missing_value", "service_name is required")
    df = df.copy()
    df["criticality"] = pd.to_numeric(df["criticality"], errors="coerce").astype("Int64")
    df = reject(df, ~df["criticality"].isin([1, 2, 3]), issues, "service_id", "invalid_value", "criticality must be 1-3")
    df = df.copy()
    df["monitoring_enabled"] = to_bool(df["monitoring_enabled"])
    return df


def prepare_category_map(raw, known_services, issues: Issues):
    df = drop_duplicate_keys(raw, "category", issues)
    return reject(df, ~df["service_id"].isin(known_services), issues, "category",
                  "unknown_service", "service_id not in service reference")


def prepare_changes(raw, known_services, issues: Issues):
    df = drop_duplicate_keys(raw, "change_id", issues).copy()

    for col in ["planned_start", "planned_end", "actual_start", "actual_end", "updated_at"]:
        df[col] = pd.to_datetime(df[col], errors="coerce")

    required = ["short_description", "change_type", "risk_level", "service_id", "change_owner",
                "planned_start", "planned_end", "status", "updated_at"]
    df = reject(df, df[required].isna().any(axis=1), issues, "change_id", "missing_value",
                "one of the required fields is empty or unparseable")
    df = reject(df, ~df["change_type"].isin(CHANGE_TYPES), issues, "change_id", "invalid_value", "unknown change_type")
    df = reject(df, ~df["risk_level"].isin(RISK_LEVELS), issues, "change_id", "invalid_value", "unknown risk_level")
    df = reject(df, ~df["status"].isin(CHANGE_STATUSES), issues, "change_id", "invalid_value", "unknown status")
    df = reject(df, df["planned_end"] <= df["planned_start"], issues, "change_id", "invalid_time_window",
                "planned_end is not after planned_start")
    df = reject(df, ~df["service_id"].isin(known_services), issues, "change_id", "unknown_service",
                "service_id not in service reference")

    started_late = df["actual_end"].notna() & df["actual_start"].notna() & (df["actual_end"] < df["actual_start"])
    for key in df.loc[started_late, "change_id"]:
        issues.add(key, "invalid_time_window", "fixed", "actual_end before actual_start; actual_end set to null")
    df = df.copy()
    df.loc[started_late, "actual_end"] = pd.NaT
    df["is_synthetic"] = True
    return df


def prepare_alerts(raw, known_services, known_incidents, issues: Issues):
    df = drop_duplicate_keys(raw, "alert_id", issues).copy()

    for col in ["first_detected_at", "last_detected_at", "resolved_at", "acknowledged_at"]:
        df[col] = pd.to_datetime(df[col], errors="coerce")
    df["occurrence_count"] = pd.to_numeric(df["occurrence_count"], errors="coerce").fillna(1).astype("Int64")
    df["acknowledged"] = to_bool(df["acknowledged"])

    required = ["alert_source", "service_id", "resource_name", "alert_name", "severity",
                "first_detected_at", "last_detected_at", "status", "acknowledged"]
    df = reject(df, df[required].isna().any(axis=1), issues, "alert_id", "missing_value",
                "one of the required fields is empty or unparseable")
    df = reject(df, ~df["severity"].isin(ALERT_SEVERITIES), issues, "alert_id", "invalid_value", "unknown severity")
    df = reject(df, df["last_detected_at"] < df["first_detected_at"], issues, "alert_id", "invalid_time_window",
                "last_detected_at before first_detected_at")
    df = reject(df, ~df["service_id"].isin(known_services), issues, "alert_id", "unknown_service",
                "service_id not in service reference")

    # A link to an incident we do not have is dropped, but the alert itself is kept
    orphan = df["related_incident_number"].notna() & ~df["related_incident_number"].isin(known_incidents)
    for key, ref in df.loc[orphan, ["alert_id", "related_incident_number"]].itertuples(index=False):
        issues.add(key, "unknown_related_incident", "fixed", f"{ref} not found in incidents; link removed")
    df = df.copy()
    df.loc[orphan, "related_incident_number"] = pd.NA
    df["is_synthetic"] = True
    return df
