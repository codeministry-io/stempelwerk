"""The common ground of the bench tests of the billing run: the ground of the invoice draft with the queue, the
commit of the job and the realtime messages patched, and no run left over from an earlier test that would refuse
the start. All data is invented.

The queue is patched because a job left in a real queue would outlive the test's transaction; a test runs the job
function itself, as test_api_fetch does for the fetch. The job's commit per customer is patched as well, so that
everything stays inside the test's transaction and is rolled back afterwards."""

from unittest.mock import patch

import frappe

from stempelwerk import api, api_contract
from stempelwerk.billing import batch
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests.draft_case import NOVEMBER, DraftCase

PERIOD = dict(NOVEMBER)


class BatchCase(DraftCase):
	"""The ground of the batch tests: the queue, the commit and the realtime messages patched, and no run left over
	from an earlier test that would refuse the start."""

	def setUp(self):
		super().setUp()
		for name, target in (
			("publish", "frappe.publish_realtime"),
			("enqueue", "frappe.enqueue"),
			("commit", "stempelwerk.billing.batch._commit"),
		):
			patcher = patch(target, return_value=None) if name == "enqueue" else patch(target)
			setattr(self, name, patcher.start())
			self.addCleanup(patcher.stop)
		frappe.db.delete("Billing Run Customer", {"parenttype": DOCTYPE})
		frappe.db.delete(DOCTYPE)

	def start(self, **values) -> str:
		return api.create_batch(**{**PERIOD, **values})["run"]

	def work(self, run: str):
		"""What the worker does with the queued job."""
		batch.job(run=run)

	def rows(self, run: str) -> dict[str, dict]:
		doc = frappe.get_doc(DOCTYPE, run)
		return {
			row.customer: {
				"outcome": row.outcome,
				# An empty Data field reads back as None or as "", depending on the database.
				"invoice": row.invoice or None,
				"reason_code": row.reason_code or None,
				"reason_text": row.reason_text,
			}
			for row in doc.customers
		}

	def events(self, user: str = "Administrator") -> list[dict]:
		"""The app's batch messages to one user; Frappe publishes events of its own, which are left out."""
		return [
			call.args[1]
			for call in self.publish.call_args_list
			if call.args[:1] == (api_contract.BATCH_EVENT,) and call.kwargs.get("user") == user
		]
