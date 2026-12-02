"""The activity report made again when a person submits a Sales Invoice that bills Timesheets of the app, so that a
draft changed by hand never goes out with a stale report. A decision of the maintainer: the submit goes through in
every case; what differs is named in one notice, and a report that cannot be made leaves the draft's report in place.

What Frappe and ERPNext do, from their source at v16.61.0:

- Submitting sets docstatus 1 and saves (Document._submit, frappe/model/document.py:1602-1605); the save writes the
  invoice and its rows (:846-848) before run_post_save_methods calls on_update and on_submit (:850, :1723-1736).
  The doc_events hooks run after the controller's own method, in the order hooks.py lists them (Document.hook,
  composer, :1931-1941). By then ERPNext's SalesInvoice.on_submit has set the invoice on the time logs it lists
  (erpnext/accounts/doctype/sales_invoice/sales_invoice.py:596, update_time_sheet :940-990), so the report read
  from the database here is the invoice as it is booked.
- Rendering a submitted invoice passes get_rendered_template: only drafts and cancelled documents can be refused by
  Print Settings (frappe/www/printview.py:251-255); the user who submits may read the invoice
  (validate_print_permission, :599-613).
- Deleting a File attached to a submitted document is refused only when its DocType protects attached files
  (File.on_trash and validate_protected_file, frappe/core/doctype/file/file.py:307-313 and :659-694). Sales Invoice
  does not set protect_attached_files (erpnext/accounts/doctype/sales_invoice/sales_invoice.json at v16.61.0); a site
  that switches it on in Customize Form gets the refusal, which is caught below like any other failure. The submitted
  invoice itself is not saved again: the File is a document of its own and the invoice's hidden field is written
  with frappe.db.set_value, which bypasses validate_update_after_submit. The File's bytes on disk go only after the
  commit (frappe.db.after_commit, file.py:311), so a rolled back submit keeps the old File whole.
- The hook runs inside the person's request, so frappe.msgprint reaches the person with the response
  (frappe/utils/messages.py:115-118 puts it in the message log).

This hook never raises, so it never stands in the way of a submit. Every write of this hook happens inside a
savepoint and is rolled back on failure, leaving the draft's report untouched. Frappe is imported inside the
functions, as everywhere in the app.
"""

from stempelwerk.billing.report_site import DOCTYPE

SAVEPOINT = "stempelwerk_report_submit"
ERROR_TITLE = "Stempelwerk activity report at submit"


def on_submit(doc, method=None):
	"""Sales Invoice on_submit: make the activity report again and replace the app's report File. Never raises: a
	booked invoice is worth more than its attachment, and the draft's report still hangs on it."""
	import frappe

	messages = len(frappe.local.message_log)
	frappe.db.savepoint(SAVEPOINT)
	try:
		found = _replace(doc)
	except Exception as error:
		frappe.db.rollback(save_point=SAVEPOINT)
		# A refusal of the renderer may have left its own message for the person; the one notice below replaces it.
		del frappe.local.message_log[messages:]
		_log(doc.name, error)
		_notify_kept()
		return
	if found:
		_notify_differences(found)


def _lists_app_timesheet(doc) -> bool:
	"""Whether the invoice lists a Timesheet that carries a Kimai id the app wrote. A value the app would not have
	written cannot be told apart from one a person keyed, so it does not count."""
	import frappe

	from stempelwerk.timesheet_fields import KIMAI_ID, parse_kimai_id

	listed = sorted({row.time_sheet for row in doc.get("timesheets") or [] if row.time_sheet})
	if not listed:
		return False
	stored = frappe.get_all(
		"Timesheet",
		filters={"name": ["in", listed], KIMAI_ID: ["is", "set"], "docstatus": ["<", 2]},
		pluck=KIMAI_ID,
	)
	for value in stored:
		try:
			parse_kimai_id(value)
		except ValueError:
			continue
		return True
	return False


def _replace(doc):
	"""Build the report from the invoice as it is booked, render it, attach it and delete the app's previous report
	File; answer how the item lines compare with the report, or None for an invoice this hook leaves alone."""
	from decimal import Decimal

	import frappe

	from stempelwerk.billing import report_site, site
	from stempelwerk.billing.report import compare_lines
	from stempelwerk.invoice_fields import ITEM_TIMESHEETS, REPORT_FILE, read_timesheets

	# A credit note and an invoice without Timesheets of the app are not ours.
	if doc.get("is_return"):
		return None
	if not _lists_app_timesheet(doc):
		return None
	# The path the draft took: the Timesheets the invoice lists and the rule kept on it. No rule means an invoice the
	# app did not draft (an amended copy keeps none, the field is no_copy), which never had a report.
	report = report_site.invoice_report(doc.name)
	if report is None:
		return None
	digits, method = site.pricing()
	lines = [(Decimal(str(row.qty)), read_timesheets(row.get(ITEM_TIMESHEETS))) for row in doc.get("items")]
	found = compare_lines(report, lines, quantity_digits=digits, method=method)

	content = report_site.render_pdf(doc.name)
	previous = frappe.db.get_value(DOCTYPE, doc.name, REPORT_FILE)
	report_site.attach_pdf(doc.name, content)
	# The document in memory is what the person's form gets back; it must name the new File, or a later update after
	# submit would see the hidden field changed against the database.
	doc.set(REPORT_FILE, frappe.db.get_value(DOCTYPE, doc.name, REPORT_FILE))
	# Last, so nothing after it can roll back a deletion whose file on disk is already queued for the commit.
	if previous and frappe.db.exists(
		"File", {"name": previous, "attached_to_doctype": DOCTYPE, "attached_to_name": doc.name}
	):
		# The app's own bookkeeping: the person has just submitted the invoice, and the File is the app's.
		frappe.delete_doc("File", previous, ignore_permissions=True)
	return found


def _log(invoice: str, error: Exception) -> None:
	"""One Error Log naming the invoice and the kind of failure, never its text: a template error may quote an
	entry's description, which is the customer's business and not the log's."""
	import frappe

	frappe.log_error(
		title=ERROR_TITLE,
		message=f"{invoice}: the activity report was not made again at submit ({type(error).__name__}); "
		"the report of the draft stays attached.",
		reference_doctype=DOCTYPE,
		reference_name=invoice,
	)


def _notify_kept() -> None:
	import frappe
	from frappe import _

	frappe.msgprint(
		_(
			"The activity report could not be made again when the invoice was submitted. The report attached to the invoice is the one from the draft and may not show changes made to the draft since."
		),
		title=_("Activity report of the draft kept"),
		indicator="orange",
	)


def _notify_differences(found) -> None:
	"""One notice naming every difference, so the person can cancel and correct the invoice if it was not meant."""
	import frappe
	from frappe import _
	from frappe.utils import escape_html

	from stempelwerk.billing.report_site import hours_text

	lines = [
		_(
			"The invoice no longer agrees with its Timesheets. The activity report was made again from the Timesheets the invoice lists now; if that was not intended, cancel the invoice and correct it."
		)
	]
	for line in found.changed:
		lines.append(
			_(
				"The hours on invoice line {0} ({1}) differ from the hours of its entries on the activity report ({2})."
			).format(line.number, hours_text(line.invoice), hours_text(line.report))
		)
	for name in found.unlisted:
		lines.append(
			_(
				"Timesheet {0} is named on an invoice line but no longer listed on the invoice, so the activity report leaves it out."
			).format(escape_html(name))
		)
	for name in found.unbilled:
		lines.append(
			_("Timesheet {0} is listed on the invoice but billed on no invoice line.").format(
				escape_html(name)
			)
		)
	for name in found.twice:
		lines.append(_("Timesheet {0} is billed on more than one invoice line.").format(escape_html(name)))
	frappe.msgprint("<br>".join(lines), title=_("Activity report made again"), indicator="orange")
