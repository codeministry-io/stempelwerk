"""The settings of version 0.3.0. The Kimai Connection of each company took their place, and the migration
(stempelwerk.patches.v0_4.connections) carried their values over. The DocType stays for one version, without
permissions and without a reader, so that the values are at hand should the migration be run again; then it goes."""

from frappe.model.document import Document


class StempelwerkSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		api_token: DF.Password | None
		company: DF.Link | None
		enabled: DF.Check
		fetch_interval: DF.Literal["Every 15 minutes", "Hourly", "Every 6 hours", "Daily"]
		kimai_url: DF.Data | None
		mark_after_import: DF.Check
		release_on_delete: DF.Check
		require_employee_mapping: DF.Check
		start_date: DF.Date | None
		sync_activity_types: DF.Literal["Off", "Released only", "All"]
		sync_create: DF.Check
		sync_customers: DF.Literal["Off", "Released only", "All"]
		sync_hide: DF.Check
		sync_projects: DF.Literal["Off", "Released only", "All"]
		sync_update: DF.Check
	# end: auto-generated types
