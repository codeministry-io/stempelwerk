"""The field Stempelwerk adds to the stock DocType Sales Invoice: the rounding rule a draft was billed with.

The activity report of a draft is rebuilt from its Timesheets whenever the print format renders, and the billed
duration of each entry follows from its recorded seconds (kept in the Timesheet's Kimai references) and the rule.
The rule is kept here because nothing else on the invoice holds it exactly: the hours of the Timesheet rows are a
Float cut to the site's precision, three places by default (0.001 h is 3.6 s), so under the rule "none" the billed
seconds could not be read back from them. One rule and the stored seconds give every billed duration exactly with the
same `round_entry` the draft used; a copy of each entry's seconds on the invoice would be a second source that could
disagree with the Timesheets.

install.py registers the field in CUSTOM_FIELDS and sets its module, so install, migrate and uninstall handle it. The
module is pure, standard library only, so it is tested without a bench."""

from types import MappingProxyType

from stempelwerk.billing.rounding import RoundingRule

DOCTYPE = "Sales Invoice"
# Every submittable DocType has amended_from, so the field has a place to follow on every ERPNext 16 site.
AFTER = "amended_from"
ROUNDING_RULE = "stempelwerk_rounding_rule"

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
)


def read_rule(value: object) -> RoundingRule | None:
	"""The rule a Sales Invoice keeps, or None for an invoice without one: one Stempelwerk did not create, or one whose
	value is no rule. None means no activity report, never a report computed with a rule nobody chose."""
	try:
		return RoundingRule(value)
	except ValueError:
		return None
