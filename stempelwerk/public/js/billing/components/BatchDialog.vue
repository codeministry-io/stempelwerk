<template>
	<div v-if="part === 'button' && keeps_batch" class="stempelwerk-billing__batch">
		<button type="button" class="btn btn-default btn-sm stempelwerk-billing__batch-runs" aria-haspopup="dialog" @click="store.show_runs()">
			{{ __("Last billing runs") }}
		</button>
		<button
			type="button"
			class="btn btn-primary btn-sm stempelwerk-billing__batch-open"
			aria-haspopup="dialog"
			:disabled="button.disabled"
			:aria-describedby="button.why ? 'stempelwerk-billing-batch-why' : undefined"
			@click="store.open_batch()"
		>
			<span v-if="button.busy" class="stempelwerk-billing__batch-spinner stempelwerk-billing__spinner" aria-hidden="true"></span>
			{{ button.label }}
		</button>
		<span v-if="button.why" id="stempelwerk-billing-batch-why" class="stempelwerk-billing__batch-why">{{ button.why }}</span>
	</div>

	<div
		v-else-if="step !== 'closed'"
		class="stempelwerk-billing__batch-layer"
		:class="layout === 'mobile' ? 'stempelwerk-billing__batch-layer--sheet' : 'stempelwerk-billing__batch-layer--modal'"
	>
		<div class="stempelwerk-billing__batch-backdrop" aria-hidden="true" @click="close"></div>
		<div
			ref="panel"
			class="stempelwerk-billing__batch-dialog"
			role="dialog"
			aria-modal="true"
			aria-labelledby="stempelwerk-billing-batch-title"
			:aria-busy="busy ? 'true' : 'false'"
			@keydown="on_key"
		>
			<header class="stempelwerk-billing__batch-head">
				<h2 id="stempelwerk-billing-batch-title" ref="heading" class="stempelwerk-billing__batch-title" tabindex="-1">{{ title }}</h2>
				<button type="button" class="btn btn-default btn-sm stempelwerk-billing__batch-close" :aria-label="__('Close')" @click="close">
					<span aria-hidden="true">×</span>
				</button>
			</header>

			<div class="stempelwerk-billing__batch-body">
				<!-- The confirmation: exactly what will happen, before anything happens. -->
				<template v-if="confirming">
					<p class="stempelwerk-billing__batch-lead">{{ facts.summary }}</p>
					<dl class="stempelwerk-billing__batch-facts">
						<div v-for="fact in facts.settings" :key="fact.label">
							<dt>{{ fact.label }}</dt>
							<dd>{{ fact.value }}</dd>
						</div>
					</dl>
					<p class="stempelwerk-billing__batch-note">{{ facts.drafts_only }}</p>

					<section v-if="facts.ready.length" aria-labelledby="stempelwerk-billing-batch-ready">
						<h3 id="stempelwerk-billing-batch-ready" class="stempelwerk-billing__batch-subtitle">{{ __("Ready ({0})", [facts.count]) }}</h3>
						<ul class="stempelwerk-billing__batch-list">
							<li v-for="row in facts.ready" :key="row.customer" class="stempelwerk-billing__batch-row">
								<span class="stempelwerk-billing__batch-customer">{{ row.customer }}</span>
								<span class="stempelwerk-billing__batch-amount">{{ row.amount }}</span>
							</li>
						</ul>
					</section>

					<section v-if="facts.skipped || facts.nothing_open" aria-labelledby="stempelwerk-billing-batch-skipped">
						<h3 id="stempelwerk-billing-batch-skipped" class="stempelwerk-billing__batch-subtitle">{{ __("Skipped") }}</h3>
						<p v-if="facts.skipped" class="stempelwerk-billing__batch-muted">{{ facts.skipped }}</p>
						<ul v-if="facts.blocked.length" class="stempelwerk-billing__batch-list">
							<li v-for="row in facts.blocked" :key="row.customer" class="stempelwerk-billing__batch-row">
								<span class="stempelwerk-billing__batch-customer">{{ row.customer }}</span>
								<span class="indicator orange stempelwerk-billing__batch-reason">{{ row.reason }}</span>
							</li>
						</ul>
						<p v-if="facts.nothing_open" class="stempelwerk-billing__batch-muted">{{ facts.nothing_open }}</p>
					</section>

					<p v-if="step === 'start_failed'" class="text-danger stempelwerk-billing__batch-error" role="alert">{{ state.batch_error }}</p>
				</template>

				<!-- The last runs, newest first; each opens its result in this dialog. -->
				<template v-else-if="step === 'runs'">
					<p v-if="state.batch_error" class="text-danger stempelwerk-billing__batch-error" role="alert">{{ state.batch_error }}</p>
					<p v-else-if="!state.batch_runs" class="stempelwerk-billing__batch-muted" role="status">{{ __("Loading the last billing runs…") }}</p>
					<p v-else-if="!runs.length" class="stempelwerk-billing__batch-muted">{{ __("No billing run has been started yet.") }}</p>
					<ul v-else class="stempelwerk-billing__batch-list">
						<li v-for="run in runs" :key="run.name" class="stempelwerk-billing__batch-row stempelwerk-billing__batch-run">
							<span class="stempelwerk-billing__batch-customer">
								<button type="button" class="btn btn-link btn-sm stempelwerk-billing__batch-show" @click="store.show_run(run.name)">
									{{ run.period ? __("{0}, {1}", [run.period, run.name]) : run.name }}
								</button>
								<span class="stempelwerk-billing__batch-muted">{{ run.started ? __("{0} · started {1}", [run.counts, run.started]) : run.counts }}</span>
							</span>
							<span :class="['indicator', run.indicator]">{{ run.state }}</span>
						</li>
					</ul>
					<a class="stempelwerk-billing__batch-link" :href="RUNS_ROUTE">{{ __("All billing runs") }}</a>
				</template>

				<!-- A run: its progress while it goes, then its result list. -->
				<template v-else>
					<div class="stempelwerk-billing__batch-progress">
						<div
							class="stempelwerk-billing__batch-bar"
							role="progressbar"
							:aria-label="__('Progress of the billing run')"
							aria-valuemin="0"
							:aria-valuemax="progress.total === null ? undefined : progress.total"
							:aria-valuenow="progress.total === null ? undefined : progress.done"
							:aria-valuetext="progress.text"
						>
							<span
								class="stempelwerk-billing__batch-fill"
								:class="{ 'stempelwerk-billing__batch-fill--unknown': progress.percent === null }"
								:style="progress.percent === null ? undefined : { width: `${progress.percent}%` }"
							></span>
						</div>
						<p class="stempelwerk-billing__batch-progress-text">
							<span :class="['indicator', run_indicator]">{{ run_state_text }}</span>
							<span>{{ progress.text }}</span>
						</p>
						<p v-if="step === 'running' && progress.current" class="stempelwerk-billing__batch-muted">{{ progress.current }}</p>
						<p v-if="step === 'running'" class="stempelwerk-billing__batch-muted">{{ __("You can close this dialog; the run goes on and its result stays under “Last billing runs”.") }}</p>
					</div>

					<p v-if="totals_text" class="stempelwerk-billing__batch-lead">{{ totals_text }}</p>
					<p v-if="state.batch_error" class="text-danger stempelwerk-billing__batch-error" role="alert">{{ state.batch_error }}</p>

					<ul v-if="rows.length" class="stempelwerk-billing__batch-list" :aria-label="__('Result per customer')">
						<li v-for="row in rows" :key="row.customer" class="stempelwerk-billing__batch-row" :data-kind="row.kind">
							<span class="stempelwerk-billing__batch-customer">
								<span>{{ row.customer }}</span>
								<a v-if="row.href" class="stempelwerk-billing__batch-link" :href="row.href">{{ __("Draft {0}", [row.invoice]) }}</a>
								<span v-if="row.reason" class="stempelwerk-billing__batch-muted">{{ row.reason }}</span>
							</span>
							<span class="stempelwerk-billing__batch-outcome">
								<span :class="['indicator', row.indicator]">
									<span v-if="row.kind === 'waiting'" class="stempelwerk-billing__batch-spinner stempelwerk-billing__spinner" aria-hidden="true"></span>
									{{ row.label }}
								</span>
								<span v-if="row.amount" class="stempelwerk-billing__batch-amount">{{ row.amount }}</span>
							</span>
						</li>
					</ul>
				</template>
			</div>

			<!-- The second question of the undo, naming the drafts it deletes. -->
			<div v-if="state.batch_confirm_undo" class="stempelwerk-billing__batch-question" role="group" aria-labelledby="stempelwerk-billing-batch-question">
				<p id="stempelwerk-billing-batch-question" class="stempelwerk-billing__batch-question-text">{{ undo_question(undo.count) }}</p>
				<p class="stempelwerk-billing__batch-muted">{{ __("The entries of these customers are open again afterwards.") }}</p>
				<div class="stempelwerk-billing__batch-actions">
					<button ref="keep" type="button" class="btn btn-default btn-sm" @click="cancel_undo">{{ __("Keep the drafts") }}</button>
					<button type="button" class="btn btn-danger btn-sm" :disabled="!undo.enabled" @click="store.undo_batch()">
						{{ undo.count === 1 ? __("Delete 1 draft") : __("Delete {0} drafts", [undo.count]) }}
					</button>
				</div>
			</div>

			<footer v-else class="stempelwerk-billing__batch-foot">
				<template v-if="confirming">
					<button type="button" class="btn btn-default btn-sm" @click="close">{{ __("Cancel") }}</button>
					<button
						type="button"
						class="btn btn-primary btn-sm"
						:disabled="!facts.can_start || step === 'starting'"
						:aria-busy="step === 'starting' ? 'true' : 'false'"
						:aria-describedby="facts.why ? 'stempelwerk-billing-batch-start-why' : undefined"
						@click="store.start_batch()"
					>
						<span v-if="step === 'starting'" class="stempelwerk-billing__batch-spinner stempelwerk-billing__spinner" aria-hidden="true"></span>
						{{ step === "start_failed" ? __("Try again") : __("Create {0} drafts", [facts.count]) }}
					</button>
					<span v-if="facts.why" id="stempelwerk-billing-batch-start-why" class="stempelwerk-billing__batch-why">{{ facts.why }}</span>
				</template>

				<template v-else-if="step === 'runs'">
					<button type="button" class="btn btn-default btn-sm" @click="close">{{ __("Close") }}</button>
					<button v-if="!state.batch_run || run_settled" type="button" class="btn btn-primary btn-sm" @click="store.open_batch()">
						{{ __("New billing run") }}
					</button>
				</template>

				<template v-else>
					<button type="button" class="btn btn-default btn-sm" @click="store.show_runs()">{{ __("Last billing runs") }}</button>
					<template v-if="retry.visible">
						<button
							type="button"
							class="btn btn-default btn-sm"
							:disabled="!retry.enabled"
							:aria-describedby="retry.why ? 'stempelwerk-billing-batch-retry-why' : undefined"
							@click="store.retry_batch()"
						>
							{{ __("Retry the failed ones") }}
						</button>
						<span v-if="retry.why" id="stempelwerk-billing-batch-retry-why" class="stempelwerk-billing__batch-why">{{ retry.why }}</span>
					</template>
					<button
						v-if="step !== 'undone'"
						ref="undo_button"
						type="button"
						class="btn btn-danger btn-sm stempelwerk-billing__batch-undo"
						:disabled="!undo.enabled"
						:aria-describedby="undo.why ? 'stempelwerk-billing-batch-undo-why' : undefined"
						@click="store.ask_undo()"
					>
						{{ __("Undo billing run") }}
					</button>
					<span v-if="step !== 'undone' && undo.why" id="stempelwerk-billing-batch-undo-why" class="stempelwerk-billing__batch-why">{{ undo.why }}</span>
					<button type="button" class="btn btn-default btn-sm" @click="close">{{ __("Close") }}</button>
				</template>
			</footer>
		</div>
	</div>
</template>

<script setup>
// The billing run of all ready customers: the button in the page head and the one dialog of the page. Each layout
// puts the button in its place (part="button"); the shell mounts the dialog once (part="dialog"). What the dialog
// shows in each step comes from batch_dialog.js; every change goes through the store, whose answers are the
// server's. Closing never stops a run: its progress stays on the button, and the result and undo of every recent
// run are reachable again through "Last billing runs", also after a reload.
import { computed, inject, nextTick, onMounted, ref, watch } from "vue";
import {
	RUNS_ROUTE,
	batch_button,
	batch_progress,
	batch_step,
	confirm_facts,
	is_settled,
	result_rows,
	retry_action,
	run_rows,
	state_label,
	undo_action,
	undo_question,
} from "../batch_dialog.js";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { currency_numbers, currency_text } from "../format.js";
import { page_state } from "../states.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({
	layout: { type: String, default: null },
	part: { type: String, default: "dialog" },
});

const store = inject(STORE_KEY);
const state = store.state;
const panel = ref(null);
const heading = ref(null);
const keep = ref(null);
const undo_button = ref(null);
let opener = null;

// A month by name in the desk's language, a range in the user's date format; outside the desk as it came.
function period_label(period) {
	if (!period) return "";
	const { moment, frappe } = globalThis;
	if (period.month) return moment ? moment(period.month, "YYYY-MM").format("MMMM YYYY") : period.month;
	const user = (day) => (frappe && frappe.datetime ? frappe.datetime.str_to_user(day) : day);
	return __("{0} to {1}", [user(period.first), user(period.last)]);
}

// The desk's prettyDate says the server's wall-clock time in words; outside the desk the time is shown as it came.
function relative(time) {
	return typeof globalThis.prettyDate === "function" ? globalThis.prettyDate(time) : time;
}

const step = computed(() => batch_step(state));
const button = computed(() => batch_button(state));
// Without access to billing nothing of the page stays (states.js, keeps), the batch place neither: its runs and its
// button would only lead to the same refusal. The empty place then collapses (".stempelwerk-billing__batch-place").
const keeps_batch = computed(() => page_state(state).keeps.length > 0);
const confirming = computed(() => ["confirm", "starting", "start_failed"].includes(step.value));
const busy = computed(() => Boolean(state.batch_busy) || step.value === "running");
const facts = computed(() =>
	confirm_facts(state.overview, state.route, period_label(state.route && state.route.period), currency_numbers(state.overview && state.overview.currency))
);
const status = computed(() => state.batch_status);
const run_settled = computed(() => is_settled(state.batch_seen));
const progress = computed(() => batch_progress(state));
const rows = computed(() =>
	result_rows(status.value, currency_numbers(status.value && status.value.currency), state.batch_planned || [])
);
const undo = computed(() => undo_action(status.value, state.batch_busy));
const retry = computed(() => retry_action(status.value, state.batch_busy));
const runs = computed(() => run_rows(state.batch_runs, period_label, relative));
const run_state_text = computed(() =>
	status.value && status.value.run ? state_label(status.value.run.state) : __("Starting…")
);
const run_indicator = computed(
	() => ({ finished: "green", finished_with_errors: "red", undone: "gray" })[step.value] || "blue"
);
// The totals of a settled run as the server counted them, the net amount in the run's currency.
const totals_text = computed(() => {
	const value = status.value;
	if (!value || !value.totals || !is_settled(value.run && value.run.state)) return "";
	const { drafts, skipped, failed, amount } = value.totals;
	const net = currency_text(amount, currency_numbers(value.currency));
	return __("{0} drafts created, {1} skipped, {2} failed · net {3}", [drafts, skipped, failed, net]);
});

const title = computed(
	() =>
		({
			confirm: __("Create drafts for all ready customers"),
			starting: __("Create drafts for all ready customers"),
			start_failed: __("Create drafts for all ready customers"),
			runs: __("Last billing runs"),
			running: __("Billing run running"),
			finished: __("Billing run finished"),
			finished_with_errors: __("Billing run finished with errors"),
			undone: __("Billing run undone"),
		})[step.value]
);

function focus_heading() {
	if (heading.value) heading.value.focus();
}

// Opening keeps the element that opened the dialog and moves the focus to its heading; a change of step that
// removed the focused element moves it there again; closing gives it back, or to the page's batch button.
watch(step, (now, before) => {
	if (props.part !== "dialog") return;
	if (now !== "closed" && before === "closed") {
		opener = document.activeElement;
		nextTick(focus_heading);
		return;
	}
	if (now === "closed") {
		const target = opener && opener.isConnected ? opener : document.querySelector(".stempelwerk-billing__batch-open");
		opener = null;
		if (target) target.focus();
		return;
	}
	nextTick(() => {
		if (panel.value && !panel.value.contains(document.activeElement)) focus_heading();
	});
});

// The question of the undo opens on "Keep the drafts", the harmless answer; leaving it goes back to "Undo".
watch(
	() => state.batch_confirm_undo,
	(open) => {
		if (props.part !== "dialog") return;
		nextTick(() => {
			if (open && keep.value) keep.value.focus();
			else if (!open && undo_button.value && !undo_button.value.disabled) undo_button.value.focus();
			else if (!open) focus_heading();
		});
	}
);

function close() {
	store.close_batch();
}

function cancel_undo() {
	store.cancel_undo();
}

function on_key(event) {
	if (event.key === "Escape") {
		event.preventDefault();
		event.stopPropagation();
		if (state.batch_confirm_undo) cancel_undo();
		else close();
		return;
	}
	if (event.key !== "Tab") return;
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next === null) return;
	event.preventDefault();
	items[next].focus();
}

// The one dialog takes up a run still going when the page opens, so a reload loses neither progress nor undo.
onMounted(() => {
	if (props.part === "dialog") store.pick_up_batch();
});
</script>

<style>
.stempelwerk-billing__batch {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: flex-end;
	gap: 8px;
}

.stempelwerk-billing__batch-open {
	display: inline-flex;
	align-items: center;
	gap: 6px;
}

/* The hint takes its own line under the buttons and never widens their group: without "contain", its length
   counted into the group's width, so a long hint pushed the whole group onto a row of its own in the head. */
.stempelwerk-billing__batch-why {
	flex-basis: 100%;
	contain: inline-size;
	text-align: right;
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__batch-spinner {
	display: inline-block;
	width: 12px;
	height: 12px;
	border: 2px solid var(--text-muted);
	border-top-color: transparent;
	border-radius: 50%;
	vertical-align: middle;
}

/* Above the desk's navbar and sidebar, as the desk's own modals are. */
.stempelwerk-billing__batch-layer {
	position: fixed;
	inset: 0;
	z-index: 1050;
	display: flex;
	align-items: center;
	justify-content: center;
}

.stempelwerk-billing__batch-backdrop {
	position: absolute;
	inset: 0;
	background: var(--text-color);
	opacity: 0.4;
}

.stempelwerk-billing__batch-dialog {
	position: relative;
	display: flex;
	flex-direction: column;
	width: min(640px, calc(100vw - 48px));
	max-height: min(85vh, 760px);
	background: var(--card-bg);
	color: var(--text-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	animation: stempelwerk-billing-batch-in var(--stempelwerk-billing-duration-long, 240ms) var(--stempelwerk-billing-ease, ease-out);
}

/* Below 768 pixels the dialog is a sheet of the full height, with room for the phone's safe areas. */
.stempelwerk-billing__batch-layer--sheet .stempelwerk-billing__batch-dialog {
	width: 100vw;
	height: 100%;
	max-height: none;
	border-radius: 0;
	padding-top: env(safe-area-inset-top);
	padding-bottom: env(safe-area-inset-bottom);
}

.stempelwerk-billing__batch-head,
.stempelwerk-billing__batch-foot,
.stempelwerk-billing__batch-question {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	padding: 12px 16px;
}

.stempelwerk-billing__batch-head {
	justify-content: space-between;
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-billing__batch-foot,
.stempelwerk-billing__batch-question {
	justify-content: flex-end;
	border-top: 1px solid var(--border-color);
}

.stempelwerk-billing__batch-question {
	display: grid;
	justify-content: stretch;
	background: var(--subtle-fg);
}

.stempelwerk-billing__batch-question-text {
	margin: 0;
	font-weight: 600;
}

.stempelwerk-billing__batch-actions {
	display: flex;
	flex-wrap: wrap;
	justify-content: flex-end;
	gap: 8px;
}

.stempelwerk-billing__batch-foot .stempelwerk-billing__batch-why {
	flex-basis: 100%;
}

.stempelwerk-billing__batch-title {
	margin: 0;
	font-size: var(--text-lg);
}

.stempelwerk-billing__batch-close {
	min-width: 32px;
}

.stempelwerk-billing__batch-body {
	display: grid;
	align-content: start;
	gap: 12px;
	padding: 16px;
	overflow-y: auto;
	flex: 1 1 auto;
}

.stempelwerk-billing__batch-lead,
.stempelwerk-billing__batch-note,
.stempelwerk-billing__batch-error,
.stempelwerk-billing__batch-muted,
.stempelwerk-billing__batch-progress-text {
	margin: 0;
}

.stempelwerk-billing__batch-note {
	padding: 8px 12px;
	background: var(--subtle-fg);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__batch-muted {
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__batch-facts {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
	gap: 8px;
	margin: 0;
}

.stempelwerk-billing__batch-facts dt {
	color: var(--text-muted);
	font-size: var(--text-sm);
	font-weight: normal;
}

.stempelwerk-billing__batch-facts dd {
	margin: 0;
}

.stempelwerk-billing__batch-subtitle {
	margin: 0 0 4px;
	font-size: var(--text-base);
	font-weight: 600;
}

.stempelwerk-billing__batch-list {
	margin: 0;
	padding: 0;
	list-style: none;
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__batch-row {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	min-height: 44px;
	padding: 8px 12px;
}

.stempelwerk-billing__batch-row + .stempelwerk-billing__batch-row {
	border-top: 1px solid var(--border-color);
}

.stempelwerk-billing__batch-customer {
	display: grid;
	gap: 2px;
	min-width: 0;
	overflow-wrap: anywhere;
}

.stempelwerk-billing__batch-outcome {
	display: grid;
	justify-items: end;
	gap: 2px;
	flex-shrink: 0;
	text-align: right;
}

.stempelwerk-billing__batch-amount {
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}

.stempelwerk-billing__batch-reason {
	white-space: normal;
	text-align: right;
}

.stempelwerk-billing__batch-link {
	color: var(--text-color);
	text-decoration: underline;
}

.stempelwerk-billing__batch-show {
	padding: 0;
	color: var(--text-color);
	text-align: left;
	text-decoration: underline;
}

.stempelwerk-billing__batch-progress {
	display: grid;
	gap: 6px;
}

.stempelwerk-billing__batch-progress-text {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.stempelwerk-billing__batch-bar {
	position: relative;
	height: 8px;
	overflow: hidden;
	background: var(--subtle-fg);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__batch-fill {
	display: block;
	height: 100%;
	background: var(--primary);
	transition: width var(--stempelwerk-billing-duration-medium, 180ms) var(--stempelwerk-billing-ease, ease-out);
}

/* The total is not known before the first event: a moving segment instead of a made-up share. */
.stempelwerk-billing__batch-fill--unknown {
	width: 30%;
	animation: stempelwerk-billing-batch-unknown 1200ms linear infinite;
}

/* In the mobile action bar the primary button takes the room; both are 44 pixels high by the shell's rule. */
.stempelwerk-billing--mobile .stempelwerk-billing__batch-open {
	flex: 1 1 auto;
	justify-content: center;
}

.stempelwerk-billing--mobile .stempelwerk-billing__batch-why {
	text-align: left;
}

@keyframes stempelwerk-billing-batch-in {
	from {
		opacity: 0;
		transform: translateY(24px);
	}
}

@keyframes stempelwerk-billing-batch-unknown {
	from {
		transform: translateX(-100%);
	}
	to {
		transform: translateX(340%);
	}
}

@media (prefers-reduced-motion: reduce) {
	.stempelwerk-billing__batch-dialog,
	.stempelwerk-billing__batch-fill--unknown {
		animation: none;
	}
}
</style>
