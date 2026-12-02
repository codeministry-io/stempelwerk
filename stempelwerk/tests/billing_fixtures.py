"""Invented example data for the billing page's browser harness (tests/billing_harness/), built with the app's own
billing modules and serialisers, so every answer the stand-in server gives the page has exactly the shape and the
arithmetic the real server would give it.

The data lives in tests/billing_harness/fixtures.json, which the harness imports; test_billing_fixtures.py holds that
file to what this module builds now, so a change of a serialiser that is not carried into the file fails there.
Regenerate it from the root of the repository with `.venv/bin/python -m stempelwerk.tests.billing_fixtures`.

Every name, project and amount here is invented.
"""

import datetime
import json
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from stempelwerk.api_contract import (
	BatchStarted,
	Currency,
	Draft,
	FetchQueued,
	MapResult,
	RunListRow,
	RunStatus,
	RunSummary,
	SelectionTotal,
	SetupProblem,
	SetupStatus,
	UndoResult,
	runs_as_json,
)
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import (
	EntryState,
	OpenEntry,
	Period,
	StaleReason,
	UnreadableTimesheet,
	build_overview,
	build_preview,
	overview_as_json,
	period_as_json,
	preview_as_json,
)
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import CustomerOutcome, Outcome, RunState, UndoDecision
from stempelwerk.mapping.rules import MappingKind, MissingPart

FILE = Path(__file__).parent / "billing_harness" / "fixtures.json"
ZONE = ZoneInfo("Europe/Berlin")
CENT = Decimal("0.01")
PERIOD = Period(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
CURRENCY = Currency("EUR", "€", True, 2, "#.###,##")

# The counters of a fetch run, as the Kimai Fetch Log stores them (kimai_fetch_log.COUNTER_FIELDS).
FETCH_COUNTERS = (
	"read",
	"created",
	"updated",
	"unchanged",
	"removed",
	"skipped_running",
	"refused",
	"not_saved",
	"unmapped",
	"marked",
	"export_caught_up",
	"export_pending",
	"users",
	"own_only",
)

MACHINES = "Beispiel Maschinenbau GmbH"
LOGISTICS = "Muster Logistik AG"
MEDIA = "Nordlicht Medien KG"
BUILDING = "Rheinwerk Bau GmbH"
CLINICS = "Sonnental Kliniken gGmbH"
WOODWORKS = "Waldblick Schreinerei GmbH"
QUIET = ("Alpenblick Hotels GmbH", "Fischer & Söhne OHG", "Kanzlei Weber Partner mbB")

HALL = MissingPart(MappingKind.PROJECT, 4711, "Neubau Halle 3")
HARBOUR = MissingPart(MappingKind.CUSTOMER, 88, "Hafenmeisterei Nord")


def entry(
	reference: int,
	day: int,
	start: str,
	minutes: int,
	person: str,
	project: str,
	activity: str,
	description: str,
	rate: str,
	*,
	item: str = "Beratung",
	state: EntryState = EntryState.READY,
	missing: tuple[MissingPart, ...] = (),
	reason: str = "",
	stale: StaleReason | None = None,
	other_company: bool = False,
) -> OpenEntry:
	hour, minute = (int(part) for part in start.split(":"))
	return OpenEntry(
		reference=f"TS-2026-{reference:05d}",
		begin=datetime.datetime(2026, 11, day, hour, minute, tzinfo=ZONE),
		person=person,
		project=project,
		activity=activity,
		item=item,
		description=description,
		seconds=minutes * 60,
		rate=Decimal(rate),
		state=state,
		missing=tuple(part.kind for part in missing),
		missing_parts=missing,
		exclusion_reason=reason,
		stale=stale,
		other_company=other_company,
	)


def abroad() -> OpenEntry:
	"""An entry of the blocked clinics whose Timesheet belongs to another company than the one Stempelwerk bills."""
	return entry(
		503,
		20,
		"10:00",
		45,
		"Erika Musterfrau",
		"Patientenportal",
		"Beratung",
		"Abstimmung mit der Schwestergesellschaft",
		"110.00",
		other_company=True,
	)


def building(mapped: bool) -> list[OpenEntry]:
	"""The blocked customer: two entries whose Kimai project has no ERPNext project yet, or, once mapped, has one."""
	hall = {"missing": ()} if mapped else {"state": EntryState.UNMAPPED, "missing": (HALL,)}
	project = HALL.kimai_name if mapped else ""
	return [
		entry(
			461,
			3,
			"07:30",
			95,
			"Jonas Beispiel",
			"Sanierung Verwaltung",
			"Bauleitung",
			"Baubesprechung vor Ort",
			"105.00",
		),
		entry(
			462,
			5,
			"13:00",
			140,
			"Jonas Beispiel",
			"Sanierung Verwaltung",
			"Planung",
			"Ausführungsplanung Dach",
			"105.00",
		),
		entry(
			463,
			10,
			"08:00",
			50,
			"Erika Musterfrau",
			"Sanierung Verwaltung",
			"Bauleitung",
			"Mängelliste fortgeschrieben",
			"105.00",
		),
		entry(
			464,
			12,
			"09:15",
			185,
			"Jonas Beispiel",
			project,
			"Planung",
			"Tragwerksabstimmung mit dem Statiker",
			"105.00",
			**hall,
		),
		entry(
			465,
			19,
			"10:00",
			75,
			"Erika Musterfrau",
			project,
			"Bauleitung",
			"Begehung Bodenplatte",
			"105.00",
			**hall,
		),
	]


def customers(world: str) -> dict[str, list[OpenEntry]]:
	"""The open entries by customer in one state of the example: "base", "mapped" (the project of the blocked
	customer mapped), "drafted" (a draft created for the first ready customer) and "batched" (a billing run created
	drafts for two ready customers and failed for the third), and "empty" (nothing open)."""
	machines = [
		entry(
			401,
			3,
			"08:12",
			68,
			"Erika Musterfrau",
			"Steuerung Linie 4",
			"Entwicklung",
			"SPS-Anbindung der Förderstrecke umgesetzt und mit der Inbetriebnahme abgestimmt",
			"95.00",
			item="Entwicklung",
		),
		entry(
			402,
			4,
			"13:05",
			107,
			"Max Mustermann",
			"Steuerung Linie 4",
			"Test",
			"Abnahmetest der Sicherheitskette, Protokoll ergänzt",
			"95.00",
			item="Entwicklung",
		),
		entry(
			403,
			6,
			"10:00",
			45,
			"Erika Musterfrau",
			"Wartungsportal",
			"Beratung",
			"Workshop zu Wartungsintervallen",
			"95.00",
		),
		entry(
			404,
			11,
			"09:20",
			232,
			"Max Mustermann",
			"Wartungsportal",
			"Entwicklung",
			"Störmeldungen aus der Leitwarte gebündelt, Filter nach Anlage und Schicht eingebaut, Exportfunktion für die Instandhaltung ergänzt und mit dem Schichtleiter durchgesprochen",
			"95.00",
			item="Entwicklung",
		),
		entry(
			405,
			13,
			"15:40",
			22,
			"Erika Musterfrau",
			"Steuerung Linie 4",
			"Dokumentation",
			"Schaltplanänderung dokumentiert",
			"95.00",
		),
		entry(
			406,
			18,
			"08:00",
			183,
			"Jonas Beispiel",
			"Wartungsportal",
			"Entwicklung",
			"Benutzerverwaltung an das Verzeichnis angebunden",
			"95.00",
			item="Entwicklung",
		),
	]
	logistics = [
		entry(
			421,
			4,
			"09:00",
			120,
			"Max Mustermann",
			"Tourenplanung",
			"Beratung",
			"Anforderungsaufnahme Disposition",
			"110.00",
		),
		entry(
			422,
			7,
			"14:10",
			38,
			"Max Mustermann",
			"Tourenplanung",
			"Beratung",
			"Rückfragen zur Schnittstelle",
			"110.00",
		),
		entry(
			423,
			14,
			"10:30",
			155,
			"Erika Musterfrau",
			"Lagerverwaltung",
			"Schulung",
			"Schulung Lagerteam Spätschicht",
			"110.00",
			item="Schulung",
		),
		entry(
			424,
			20,
			"11:00",
			30,
			"Erika Musterfrau",
			"Lagerverwaltung",
			"Beratung",
			"Telefonat zur Inventur",
			"110.00",
			state=EntryState.EXCLUDED,
			reason="Kulanz",
		),
		entry(
			425,
			25,
			"08:45",
			97,
			"Max Mustermann",
			"Tourenplanung",
			"Beratung",
			"Auswertung Pilotwoche",
			"110.00",
		),
		# Two freed Timesheets the fetch found no longer matching Kimai: left out, never billed, not blocking.
		entry(
			426,
			26,
			"09:00",
			60,
			"Max Mustermann",
			"Tourenplanung",
			"Beratung",
			"Abstimmung Fahrerplan",
			"110.00",
			stale=StaleReason.GONE,
		),
		entry(
			427,
			27,
			"14:00",
			45,
			"Erika Musterfrau",
			"Lagerverwaltung",
			"Beratung",
			"Nachbereitung Inventur",
			"110.00",
			stale=StaleReason.CHANGED,
		),
	]
	media = [
		entry(
			441,
			5,
			"10:00",
			90,
			"Erika Musterfrau",
			"Relaunch Website",
			"Konzeption",
			"Seitenstruktur und Navigation",
			"85.00",
		),
		entry(
			442,
			12,
			"13:30",
			210,
			"Jonas Beispiel",
			"Relaunch Website",
			"Entwicklung",
			"Vorlagen für Artikelseiten",
			"85.00",
			item="Entwicklung",
		),
		entry(
			443,
			26,
			"09:00",
			44,
			"Erika Musterfrau",
			"Relaunch Website",
			"Abstimmung",
			"Abnahme mit der Redaktion",
			"85.00",
		),
	]
	clinics = [
		entry(
			481,
			6,
			"08:30",
			60,
			"Max Mustermann",
			"Terminbuchung",
			"Beratung",
			"Datenschutzfolgenabschätzung besprochen",
			"120.00",
		),
		entry(
			482,
			17,
			"14:00",
			125,
			"Max Mustermann",
			"Terminbuchung",
			"Entwicklung",
			"Erinnerungen per SMS vorbereitet",
			"120.00",
			item="Entwicklung",
		),
	]
	by_customer = {
		MACHINES: machines,
		LOGISTICS: logistics,
		MEDIA: media,
		BUILDING: building(world == "mapped"),
		CLINICS: [*clinics, abroad()],
		# Every open entry of this customer is hidden from the user by a User Permission: only their number is known.
		WOODWORKS: [],
		**{name: [] for name in QUIET},
	}
	if world == "empty":
		return {name: [] for name in by_customer}
	if world in {"drafted", "batched"}:
		by_customer[MACHINES] = []
	if world == "batched":
		by_customer[LOGISTICS] = [value for value in logistics if value.state == EntryState.EXCLUDED]
	return by_customer


def unassigned() -> list[OpenEntry]:
	"""Entries whose Kimai customer has no ERPNext customer yet; the second one's project belongs to the clinics."""
	return [
		entry(
			497,
			9,
			"10:00",
			80,
			"Jonas Beispiel",
			"",
			"Beratung",
			"Erstgespräch Liegeplatzverwaltung",
			"100.00",
			state=EntryState.UNMAPPED,
			missing=(HARBOUR,),
		),
		entry(
			498,
			21,
			"11:30",
			45,
			"Max Mustermann",
			"Terminbuchung",
			"Beratung",
			"Rückruf zur Schnittstelle",
			"120.00",
			state=EntryState.UNMAPPED,
			missing=(HARBOUR,),
		),
	]


UNREADABLE = (UnreadableTimesheet("TS-2026-00502", CLINICS, "several_time_logs"),)
CONFLICTS = {CLINICS: ["TS-2026-00498"]}
# The open Timesheets the user may not read, by customer: all that the page learns of them is how many there are.
HIDDEN = {WOODWORKS: 3}
WORLDS = ("base", "mapped", "drafted", "batched", "empty")


def overview(world: str, rule: RoundingRule) -> dict:
	# The empty world has nothing open at all: no entries, no conflict and nothing unreadable.
	empty = world == "empty"
	result = build_overview(
		customers(world),
		() if empty else unassigned(),
		rule=rule,
		grouping=Grouping.PROJECT,
		unit=CENT,
		zone=ZONE,
		conflicts=None if empty else CONFLICTS,
		unreadable=() if empty else UNREADABLE,
		hidden=None if empty else HIDDEN,
	)
	return overview_as_json(result)


def previews(entries: list[OpenEntry], hidden: int = 0) -> dict:
	return {
		rule.value: {
			grouping.value: preview_as_json(
				build_preview(entries, rule=rule, grouping=grouping, unit=CENT, zone=ZONE, hidden=hidden)
			)
			for grouping in Grouping
		}
		for rule in RoundingRule
	}


def moment(day: int, time: str) -> datetime.datetime:
	hour, minute, second = (int(part) for part in time.split(":"))
	return datetime.datetime(2026, 12, day, hour, minute, second)


def outcome(customer: str, invoice: str) -> CustomerOutcome:
	row = next(
		row for row in overview("base", RoundingRule.FIFTEEN)["customers"] if row["customer"] == customer
	)
	return CustomerOutcome(
		customer=customer,
		outcome=Outcome.DRAFT_CREATED,
		invoice=invoice,
		amount=Decimal(row["amount"]),
		hours=Decimal(row["duration"]["billed_hours"]),
		entries=row["counts"]["billed"],
	)


def run(state: RunState, outcomes: tuple[CustomerOutcome, ...], finished: bool) -> dict:
	summary = RunSummary(
		name="SW-RUN-2026-0007",
		state=state,
		period=PERIOD,
		rule=RoundingRule.FIFTEEN,
		grouping=Grouping.PROJECT,
		started_by="erika.musterfrau@example.com",
		started_on=moment(2, "08:20:05"),
		finished_on=moment(2, "08:20:31") if finished else None,
	)
	drafts = tuple(row.invoice for row in outcomes if row.invoice)
	undo = UndoDecision(
		allowed=finished,
		refusal=None if finished else "not_finished",
		blocking_invoice=None,
		to_delete=drafts,
		already_deleted=(),
	)
	return RunStatus(summary, outcomes, undo, CURRENCY).as_json()


def batch() -> dict:
	machines = outcome(MACHINES, "ACC-SINV-2026-00118")
	logistics = outcome(LOGISTICS, "ACC-SINV-2026-00119")
	failed = CustomerOutcome(
		customer=MEDIA,
		outcome=Outcome.FAILED,
		reason_code="error",
		reason_text="Für den Artikel Entwicklung fehlt ein Preis in der Preisliste Standard-Vertrieb.",
	)
	blocked = (
		CustomerOutcome(
			customer=BUILDING,
			outcome=Outcome.BLOCKED,
			reason_code="blocked",
			reason_text="2 Einträge nicht zugeordnet",
		),
		CustomerOutcome(
			customer=CLINICS,
			outcome=Outcome.BLOCKED,
			reason_code="blocked",
			reason_text="Konflikt und unlesbarer Timesheet",
		),
	)
	return {
		"running": run(RunState.RUNNING, (machines,), finished=False),
		"finished": run(
			RunState.FINISHED,
			(machines, logistics, outcome(MEDIA, "ACC-SINV-2026-00120"), *blocked),
			finished=True,
		),
		"finished_with_errors": run(
			RunState.FINISHED_WITH_ERRORS, (machines, logistics, failed, *blocked), finished=True
		),
	}


def last_run(status: str, counts: tuple[int, ...], error: dict | None = None) -> dict:
	return {
		"last_run": {
			"name": "KFL-2026-00231",
			"started": "2026-12-02 08:00:03",
			"finished": "2026-12-02 08:00:41",
			"status": status,
			"counts": dict(zip(FETCH_COUNTERS, counts, strict=True)),
			"error": error,
		}
	}


def build() -> dict:
	machines = customers("base")[MACHINES]
	summary = RunSummary(
		"SW-RUN-2026-0006",
		RunState.FINISHED,
		Period(datetime.date(2026, 10, 1), datetime.date(2026, 10, 31)),
		RoundingRule.FIFTEEN,
		Grouping.PROJECT,
		"erika.musterfrau@example.com",
		moment(1, "09:02:00"),
		moment(1, "09:02:40"),
	)
	return {
		"about": "Invented example data for the billing harness; generated by stempelwerk/tests/billing_fixtures.py.",
		"period": period_as_json(PERIOD),
		"currency": CURRENCY.as_json(),
		"overview": {world: {rule.value: overview(world, rule) for rule in RoundingRule} for world in WORLDS},
		"previews": {
			MACHINES: {"base": previews(machines)},
			LOGISTICS: {"base": previews(customers("base")[LOGISTICS])},
			MEDIA: {"base": previews(customers("base")[MEDIA])},
			BUILDING: {"base": previews(building(False)), "mapped": previews(building(True))},
			CLINICS: {"base": previews(customers("base")[CLINICS])},
			WOODWORKS: {"base": previews([], HIDDEN[WOODWORKS])},
		},
		"nothing_open": previews([]),
		"unassigned": previews(unassigned()),
		"fetch_status": {
			"partial": last_run("partial", (214, 48, 6, 157, 0, 1, 1, 1, 3, 54, 54, 0, 7, 0)),
			"success": last_run("success", (12, 12, 0, 0, 0, 0, 0, 0, 0, 12, 12, 0, 3, 0)),
			"failed": last_run(
				"failed", (0,) * 14, {"code": "unreachable", "message": "Kimai antwortet nicht."}
			),
		},
		"fetch_now": FetchQueued(True, "fetch-kimai-0815").as_json(),
		"setup_status": {
			"ready": SetupStatus(frozenset(), True).as_json(),
			"not_set_up": SetupStatus(
				frozenset({SetupProblem.TOKEN_MISSING, SetupProblem.START_DATE_MISSING}), True
			).as_json(),
		},
		"selection_total": SelectionTotal.of(
			[entry.seconds for entry in machines[:2]], RoundingRule.FIFTEEN
		).as_json(),
		"map": MapResult("KM-0042", 2).as_json(),
		"create_draft": Draft(
			"ACC-SINV-2026-00117", "/private/files/leistungsnachweis-ACC-SINV-2026-00117.pdf"
		).as_json(),
		"create_batch": BatchStarted("SW-RUN-2026-0007").as_json(),
		"batch_status": batch(),
		"batch_runs": runs_as_json([RunListRow(summary, 4, 1, 0)]),
		"undo_batch": UndoResult(
			"SW-RUN-2026-0007", ("ACC-SINV-2026-00118", "ACC-SINV-2026-00119"), None
		).as_json(),
	}


def text() -> str:
	return json.dumps(build(), ensure_ascii=False, separators=(",", ":")) + "\n"


if __name__ == "__main__":
	FILE.write_text(text(), encoding="utf-8")
