"""Incident event log: cleaning, validation and point-in-time incident records."""
import pandas as pd

from opslens.config import SLA_DUE_SOON_SHARE, SLA_TARGET_HOURS
from opslens.validation import Issues

DATETIME_COLUMNS = ["opened_at", "sys_created_at", "sys_updated_at", "resolved_at", "closed_at"]
EVENT_KEY = ["number", "sys_updated_at", "sys_mod_count"]

OPEN_STATES = {"New", "Active", "Awaiting User Info", "Awaiting Vendor", "Awaiting Problem", "Awaiting Evidence"}
STATE_GROUPS = {
    "New": "New",
    "Active": "In Progress",
    "Awaiting User Info": "On Hold",
    "Awaiting Vendor": "On Hold",
    "Awaiting Problem": "On Hold",
    "Awaiting Evidence": "On Hold",
    "Resolved": "Resolved",
    "Closed": "Closed",
}


def read_event_log(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def clean_events(raw, issues: Issues):
    df = raw.copy()

    # "?" is the dataset's placeholder for unknown values
    df = df.replace({"?": pd.NA, "": pd.NA})

    # -100 is not a real state
    bad_state = df["incident_state"] == "-100"
    for number in df.loc[bad_state, "number"]:
        issues.add(number, "invalid_incident_state", "fixed", "state -100 set to null")
    df.loc[bad_state, "incident_state"] = pd.NA

    # Timestamps are day-first strings like 29/2/2016 01:16
    for col in DATETIME_COLUMNS:
        df[col] = pd.to_datetime(df[col], dayfirst=True, errors="coerce")

    # "2 - High" -> 2, so priority/impact/urgency can be sorted and compared
    for col in ["impact", "urgency", "priority"]:
        df[f"{col}_level"] = df[col].str.extract(r"^(\d+)", expand=False).astype("Int64")

    for col in ["reassignment_count", "reopen_count", "sys_mod_count"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    for col in ["active", "made_sla", "knowledge", "u_priority_confirmation"]:
        df[col] = df[col].map({"true": True, "false": False, "True": True, "False": False}).astype("boolean")

    # Events without the fields needed to place them in time cannot be used
    unusable = df["number"].isna() | df["opened_at"].isna() | df["sys_updated_at"].isna()
    for number in df.loc[unusable, "number"].fillna("<missing>"):
        issues.add(number, "missing_required_field", "rejected", "number, opened_at or sys_updated_at missing")
    df = df[~unusable]

    duplicated = df.duplicated(subset=EVENT_KEY, keep="first")
    for number in df.loc[duplicated, "number"]:
        issues.add(number, "duplicate_event", "rejected", "same number, sys_updated_at and sys_mod_count")
    return df[~duplicated].copy()


def build_incidents(events, as_of, category_map, issues: Issues):
    """One row per incident, describing it as it looked at `as_of`.

    The source rows carry the incident's *final* resolved_at/closed_at even on
    early events, so those values are only trusted once the incident has
    actually reached that state by `as_of`.
    """
    visible = events[events["sys_updated_at"] <= as_of].copy()
    visible["_row"] = range(len(visible))

    latest = (
        visible.sort_values(["number", "sys_updated_at", "sys_mod_count", "_row"])
        .groupby("number", sort=False)
        .tail(1)
        .set_index("number")
    )
    agg = visible.groupby("number").agg(
        opened_at=("opened_at", "min"),
        event_count=("number", "size"),
        reassignment_count=("reassignment_count", "max"),
        reopen_count=("reopen_count", "max"),
        assignment_group_count=("assignment_group", "nunique"),
    )

    inc = agg.join(latest[[
        "incident_state", "sys_updated_at", "resolved_at", "closed_at", "made_sla",
        "priority", "priority_level", "impact", "urgency", "category", "subcategory",
        "contact_type", "assignment_group", "assigned_to",
    ]])
    inc.index.name = "incident_number"
    inc = inc.reset_index()

    flags = {n: [] for n in inc["incident_number"]}

    state = inc["incident_state"]
    unknown_state = state.isna()
    inc["current_state"] = state.fillna("Unknown")
    inc["state_group"] = state.map(STATE_GROUPS).fillna("Unknown")
    # An unknown state is treated as open so that it is not silently hidden
    inc["is_open"] = state.isin(OPEN_STATES) | unknown_state
    for n in inc.loc[unknown_state, "incident_number"]:
        flags[n].append("unknown_state")

    resolved_state = state.isin(["Resolved", "Closed"])
    inc["resolved_at"] = inc["resolved_at"].where(resolved_state & (inc["resolved_at"] <= as_of))
    inc["closed_at"] = inc["closed_at"].where((state == "Closed") & (inc["closed_at"] <= as_of))

    missing_resolved = resolved_state & inc["resolved_at"].isna()
    for n in inc.loc[missing_resolved, "incident_number"]:
        flags[n].append("missing_resolved_at")
        issues.add(n, "missing_resolved_at", "flagged", "resolved/closed without a usable resolved_at")

    before_open = inc["resolved_at"] < inc["opened_at"]
    for n in inc.loc[before_open, "incident_number"]:
        flags[n].append("resolved_before_opened")
        issues.add(n, "resolved_before_opened", "fixed", "resolved_at earlier than opened_at; set to null")
    inc.loc[before_open, "resolved_at"] = pd.NaT

    updated_before_open = inc["sys_updated_at"] < inc["opened_at"]
    for n in inc.loc[updated_before_open, "incident_number"]:
        flags[n].append("updated_before_opened")
        issues.add(n, "updated_before_opened", "flagged", "first update is earlier than opened_at")

    inc["resolution_hours"] = (inc["resolved_at"] - inc["opened_at"]).dt.total_seconds() / 3600
    inc["age_hours"] = ((as_of - inc["opened_at"]).dt.total_seconds() / 3600).where(inc["is_open"])
    inc["hours_since_update"] = (as_of - inc["sys_updated_at"]).dt.total_seconds() / 3600
    inc = inc.rename(columns={"sys_updated_at": "last_updated_at", "made_sla": "made_sla_source"})

    inc = add_sla_columns(inc, as_of)
    inc["ownership_status"] = ownership_status(inc["assignment_group"], inc["assigned_to"])

    inc["service_id"] = inc["category"].map(category_map)
    inc["service_mapping"] = inc["service_id"].notna().map({True: "category_map", False: "unmapped"})

    inc["quality_flags"] = inc["incident_number"].map(lambda n: ",".join(flags[n]) or None)
    inc = inc.drop(columns=["incident_state"])
    return inc


def add_sla_columns(inc, as_of):
    """Closed/resolved incidents keep the source system's made_sla verdict.
    Open incidents are measured against the reference targets in config."""
    inc = inc.copy()
    target = inc["priority_level"].map(SLA_TARGET_HOURS).astype("float")
    inc["sla_target_hours"] = target
    inc["sla_due_at"] = inc["opened_at"] + pd.to_timedelta(target, unit="h")

    status = pd.Series("Unknown", index=inc.index, dtype="object")
    basis = pd.Series("source made_sla", index=inc.index, dtype="object")

    closed = ~inc["is_open"]
    status[closed & (inc["made_sla_source"] == True)] = "Met"  # noqa: E712 - nullable boolean
    status[closed & (inc["made_sla_source"] == False)] = "Missed"  # noqa: E712

    is_open = inc["is_open"] & target.notna()
    age = (as_of - inc["opened_at"]).dt.total_seconds() / 3600
    basis[inc["is_open"]] = "reference target"
    status[is_open] = "Within target"
    status[is_open & (age >= target * SLA_DUE_SOON_SHARE)] = "Due soon"
    status[is_open & (age > target)] = "Breached"

    inc["sla_status"] = status
    inc["sla_basis"] = basis
    return inc


def ownership_status(group, person):
    status = pd.Series("Assigned", index=group.index, dtype="object")
    status[group.notna() & person.isna()] = "No individual assignee"
    status[group.isna()] = "No assignment group"
    return status
