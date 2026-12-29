"""Projects that go to Kimai with their period, their hours and their numbers, and what the requests named. All data is
invented."""

import json
from unittest.mock import patch

import frappe

from stempelwerk.kimai import site
from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.sync.project_fields import Field, Group
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.release_case import NOTE, ReleaseCase
from stempelwerk.tests.two_connections import IDS

FIELDS = {field.value for field in Field}


class ProjectFieldsCase(ReleaseCase):
	"""The project of each company is released and in Kimai under its name; no group of fields is on yet."""

	def setUp(self):
		super().setUp()
		self.bodies: list[tuple[str, str, dict]] = []
		inner = site.transport

		def recorded(request):
			if request.body is not None:
				self.bodies.append((request.method, request.url, json.loads(request.body)))
			return inner(request)

		hook = patch.object(site, "transport", recorded)
		hook.start()
		self.addCleanup(hook.stop)
		for side in self.sides:
			side.kimai.permissions |= SYNC_PERMISSIONS | {"time_project"}
			self.release(side, "Customer", side.customer)
			self.release(side, "Project", side.project)
			self.assertEqual(self.failures(self.sync(side)), [])
		self.assertEqual(frappe.db.count(NOTE), 0)
		self.forget_requests()

	def forget_requests(self) -> None:
		self.bodies.clear()
		for side in self.sides:
			side.kimai.requests.clear()

	def on(self, *groups: Group, side=None) -> None:
		for group in groups:
			kimai_connection.switch_project_fields_on((side or self.a).company, group)

	def off(self, *groups: Group, side=None) -> None:
		for group in groups:
			kimai_connection.switch_project_fields_off((side or self.a).company, group)

	def save(self, project: str, **values) -> None:
		frappe.get_doc("Project", project).update(values).save()

	def new_project(self, name: str, side=None, **values) -> str:
		"""A released project Kimai does not hold yet."""
		side = side or self.a
		project = self.project(name, side.customer, side)
		if values:
			self.save(project, **values)
		self.release(side, "Project", project)
		return project

	def failures(self, results) -> list:
		return [one for result in results for one in result.outcomes if one.result == "failed"]

	def run_a(self):
		"""One run of the first connection."""
		return self.sync(self.a)[0]

	def held(self, project: str | None = None, side=None):
		"""The project as Kimai answers it to whoever reads it next."""
		side = side or self.a
		kimai_id = frappe.db.get_value(
			"Kimai Mapping",
			{"company": side.company, "kind": "Project", "target": project or side.project},
			"kimai_id",
		)
		seen = side.kimai.requests.copy()
		record = next(one for one in side.kimai.client().projects() if one.id == int(kimai_id))
		side.kimai.requests[:] = seen
		return record

	def named(self) -> list[dict]:
		"""What each request named of the fields, the requests that named none left out."""
		return [body for _, _, body in self.bodies if FIELDS.intersection(body)]

	def mapped_id(self) -> int:
		return IDS["project"]
