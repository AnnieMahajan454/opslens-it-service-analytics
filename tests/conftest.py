import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

COLUMNS = ("number,incident_state,active,reassignment_count,reopen_count,sys_mod_count,made_sla,caller_id,opened_by,"
           "opened_at,sys_created_by,sys_created_at,sys_updated_by,sys_updated_at,contact_type,location,category,"
           "subcategory,u_symptom,cmdb_ci,impact,urgency,priority,assignment_group,assigned_to,knowledge,"
           "u_priority_confirmation,notify,problem_id,rfc,vendor,caused_by,closed_code,resolved_by,resolved_at,"
           "closed_at").split(",")

AS_OF = pd.Timestamp("2016-05-31 15:00")


def event(number, state, updated, mod, opened="31/5/2016 10:00", priority="3 - Moderate", made_sla="true",
          resolved="?", closed="1/6/2016 12:00", group="Group 1", person="Resolver 1", category="Category 1"):
    row = {c: "?" for c in COLUMNS}
    row.update(number=number, incident_state=state, active="true", reassignment_count="0", reopen_count="0",
               sys_mod_count=str(mod), made_sla=made_sla, opened_at=opened, sys_updated_at=updated,
               contact_type="Phone", category=category, impact="2 - Medium", urgency="2 - Medium",
               priority=priority, assignment_group=group, assigned_to=person, knowledge="false",
               u_priority_confirmation="false", notify="Do Not Notify", resolved_at=resolved, closed_at=closed)
    return row


def frame(rows):
    return pd.DataFrame(rows, columns=COLUMNS)


@pytest.fixture
def as_of():
    return AS_OF
