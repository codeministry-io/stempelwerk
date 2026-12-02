"""The fields Stempelwerk adds to the stock DocTypes Sales Invoice and Sales Invoice Item: the rounding rule a draft
was billed with, the File of its activity report, and the Timesheets each item line bills.

The activity report of a draft is rebuilt from its Timesheets whenever the print format renders, and the billed
duration of each entry follows from its recorded seconds (kept in the Timesheet's Kimai references) and the rule.
The rule is kept here because nothing else on the invoice holds it exactly: the hours of the Timesheet rows are a
Float cut to the site's precision, three places by default (0.001 h is 3.6 s), so under the rule "none" the billed
seconds could not be read back from them. One rule and the stored seconds give every billed duration exactly with the
same `round_entry` the draft used; a copy of each entry's seconds on the invoice would be a second source that could
disagree with the Timesheets.

install.py registers the fields in CUSTOM_FIELDS and sets their module, so install, migrate and uninstall handle them. The
module is pure, standard library only, so it is tested without a bench."""

from types import MappingProxyType

from stempelwerk.billing.rounding import RoundingRule

DOCTYPE = "Sales Invoice"
# Every submittable DocType has amended_from, so the field has a place to follow on every ERPNext 16 site.
AFTER = "amended_from"
ROUNDING_RULE = "stempelwerk_rounding_rule"
REPORT_FILE = "stempelwerk_report_file"

# Written out, because the translation guard reads the label from the source (stempelwerk/tests/translation_sources.py).
# A Data field and not a Select: its value is read back only through parse_rule, and a Select would offer the option
# "none" to translation as if it were a word. Hidden, read-only, left behind by duplicate and amend (a copied invoice
# was not built from Stempelwerk's preview), and kept off printouts.
FIELDS = (
	MappingProxyType(
		{
			"fieldname": ROUNDING_RULE,
			"fieldtype": "Data",
			"label": "Rounding Rule",
			"insert_after": AFTER,
			"read_only": 1,
			"hidden": 1,
			"no_copy": 1,
			"print_hide": 1,
			"translatable": 0,
		}
	),
	# The name of the File that holds the app's activity report, so the submit replaces exactly that File
	# (stempelwerk.billing.report_submit). The name and not a pattern of the file name: a person may rename the
	# attachment or attach a file called alike, and neither may decide which File is replaced. A Data field and no
	# Link, because a Link would keep Frappe from deleting the File it names (check_if_doc_is_linked,
	# frappe/model/delete_doc.py at v16.61.0).
	MappingProxyType(
		{
			"fieldname": REPORT_FILE,
			"fieldtype": "Data",
			"label": "Activity Report File",
			"insert_after": ROUNDING_RULE,
			"read_only": 1,
			"hidden": 1,
			"no_copy": 1,
			"print_hide": 1,
			"translatable": 0,
		}
	),
)

# The Timesheets each item line of a draft bills. ERPNext's item row has no link to a Timesheet, so without it the
# submit could not compare the lines with the report one by one; a line a person adds has none.
ITEM_DOCTYPE = "Sales Invoice Item"
ITEM_TIMESHEETS = "stempelwerk_timesheets"
ITEM_FIELDS = (
	MappingProxyType(
		{
			"fieldname": ITEM_TIMESHEETS,
			"fieldtype": "Small Text",
			"label": "Billed Timesheets",
			# Every item row of ERPNext 16 has a description, so the field has a place to follow on every site.
			"insert_after": "description",
			"read_only": 1,
			"hidden": 1,
			"no_copy": 1,
			"print_hide": 1,
			"translatable": 0,
		}
	),
)


def timesheets_text(names) -> str:
	"""The Timesheets of a line as the item field keeps them: one name per line. A name that is blank or holds a
	line break would not read back as itself, so it is refused."""
	values = tuple(names)
	for name in values:
		if not name.strip() or "\n" in name or "\r" in name:
			raise ValueError(f"the Timesheet name {name!r} cannot be kept one per line")
	return "\n".join(values)


def read_timesheets(value: str | None) -> tuple[str, ...]:
	"""The Timesheets an item row names; none for a line a person added."""
	return tuple(line.strip() for line in (value or "").splitlines() if line.strip())


def read_rule(value: object) -> RoundingRule | None:
	"""The rule a Sales Invoice keeps, or None for an invoice without one: one Stempelwerk did not create, or one whose
	value is no rule. None means no activity report, never a report computed with a rule nobody chose."""
	try:
		return RoundingRule(value)
	except ValueError:
		return None
