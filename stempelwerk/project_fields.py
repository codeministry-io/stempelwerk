"""The fields Stempelwerk adds to the stock DocType Project: its budget of hours, and whether it counts for the whole
project or per month. ERPNext has a field for neither.

A person fills them in. They are always there, whatever a connection sends; what Kimai gets of them is decided in
stempelwerk.sync.project_fields. install.py registers them in CUSTOM_FIELDS and sets their module, so install, migrate
and uninstall handle them. The module is pure, so it is tested without a bench."""

from types import MappingProxyType

DOCTYPE = "Project"
# The hours stand below the dates they are planned for (erpnext/projects/doctype/project/project.json at v16.61.0).
AFTER = "expected_end_date"

HOURS_BUDGET = "stempelwerk_hours_budget"
HOURS_MONTHLY = "stempelwerk_hours_monthly"

# Every label and description is written out here, because the translation guard reads them from the source without
# running the module (stempelwerk/tests/translation_sources.py).
FIELDS = (
	MappingProxyType(
		{
			"fieldname": HOURS_BUDGET,
			"fieldtype": "Float",
			"label": "Hours Budget",
			"description": "The hours planned for this project. They go to Kimai when its Kimai connection sends the hours budget.",
			"insert_after": AFTER,
			"non_negative": 1,
			"print_hide": 1,
		}
	),
	MappingProxyType(
		{
			"fieldname": HOURS_MONTHLY,
			"fieldtype": "Check",
			"label": "Per Month",
			"description": "The hours budget counts for each month instead of the whole project.",
			"default": "0",
			"insert_after": HOURS_BUDGET,
			"print_hide": 1,
		}
	),
)
