"""The check field "Sync to Kimai" that Stempelwerk adds to Customer, Project and Activity Type.

With the field a person releases one record for Kimai. It counts where the Stempelwerk Settings set the kind of the
record to "Released only": then only the ticked records are noted and sent (settings_rules.sync_notes). With "All"
every record of the kind goes, with "Off" none, whatever the field says. A record is never released by default, and
a copy of a released record is not released either: a release is given record by record.

The field is offered as a filter of the list (`in_standard_filter`, a property of a Custom Field as of a field of a
DocType, frappe/custom/doctype/custom_field/custom_field.json at v16.61.0), so a person sees at a glance which
records are released.

install.py registers the definitions in CUSTOM_FIELDS and sets their module, so install, migrate and uninstall
handle them like the fields on Timesheet. The module is pure, standard library only, so it is tested without a
bench."""

from types import MappingProxyType

FIELD = "stempelwerk_sync_to_kimai"

# Ticked by a person, so not read-only; left behind by a duplicate; nothing for a printout.
_COMMON = {"default": "0", "in_standard_filter": 1, "no_copy": 1, "print_hide": 1}

# Every label and description is written out here, because the translation guard reads them from the source
# without running the module (stempelwerk/tests/translation_sources.py). Each field stands behind a field of its
# DocType that also says whether the record is in use (customer.json, project.json and activity_type.json of
# ERPNext at v16.61.0).
_FIELDS = {
	"Customer": {
		"fieldname": FIELD,
		"fieldtype": "Check",
		"label": "Sync to Kimai",
		"description": "Releases this customer for Kimai. It counts while the Stempelwerk Settings send customers as Released only; with All every customer is sent, with Off none.",
		"insert_after": "disabled",
		**_COMMON,
	},
	"Project": {
		"fieldname": FIELD,
		"fieldtype": "Check",
		"label": "Sync to Kimai",
		"description": "Releases this project for Kimai. It counts while the Stempelwerk Settings send projects as Released only; with All every project is sent, with Off none.",
		"insert_after": "is_active",
		**_COMMON,
	},
	"Activity Type": {
		"fieldname": FIELD,
		"fieldtype": "Check",
		"label": "Sync to Kimai",
		"description": "Releases this activity type for Kimai. It counts while the Stempelwerk Settings send activity types as Released only; with All every activity type is sent, with Off none.",
		"insert_after": "disabled",
		**_COMMON,
	},
}

# The fields per DocType in the form install.CUSTOM_FIELDS takes, none of them open to a change by a caller, since
# install.py hands the same definitions to every site.
FIELDS = MappingProxyType({doctype: (MappingProxyType(field),) for doctype, field in _FIELDS.items()})
