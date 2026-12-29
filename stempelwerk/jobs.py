"""The language of the background jobs of the app: that of the System Settings, for every one of them alike.

What a fetch or a sync writes down is read by several people, so it does not follow the one who started the run."""

SCHEDULED_JOB = "frappe.core.doctype.scheduled_job_type.scheduled_job_type.run_scheduled_job"


def before_job(method: str, kwargs: dict | None = None) -> None:
	"""The hook Frappe calls ahead of every job of the site; those of other apps are left alone.

	Frappe would take the language of the user of the job with the first text it translates, unless that is settled
	(`lang_resolved`, frappe/utils/translations.py at v16.68.0). A scheduled entry runs inside a job of Frappe that
	names it (ScheduledJobType.enqueue). A job that runs at once inside a request belongs to the person who made it."""
	import frappe

	if method == SCHEDULED_JOB:
		method = (kwargs or {}).get("job_type") or ""
	if not method.startswith("stempelwerk.") or getattr(frappe.local, "request", None):
		return
	language = frappe.get_system_settings("language")
	if language:
		frappe.local.lang = language
		frappe.local.job.lang_resolved = True
