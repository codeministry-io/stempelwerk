<template>
	<div ref="root" class="stempelwerk-import__period">
		<!-- The period is shown whenever the route knows it; a skeleton only before the page has read its URL. -->
		<span v-if="!label" class="stempelwerk-import__period-skeleton" role="status" :aria-label="__('Loading the period…')"></span>
		<template v-else>
		<button type="button" class="btn btn-default btn-sm" :aria-label="labels.previous" @click="store.shift_period(-1)">
			<span aria-hidden="true">‹</span>
		</button>
		<button
			ref="trigger"
			type="button"
			class="btn btn-default btn-sm stempelwerk-import__period-label"
			aria-haspopup="dialog"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="panel_id"
			@click="toggle"
		>{{ label }}</button>
		<button type="button" class="btn btn-default btn-sm" :aria-label="labels.next" @click="store.shift_period(1)">
			<span aria-hidden="true">›</span>
		</button>
		</template>

		<div
			v-if="container === 'sheet'"
			v-show="open"
			class="stempelwerk-import__period-backdrop"
			aria-hidden="true"
			@click="close(true)"
		></div>
		<div
			:id="panel_id"
			ref="panel"
			role="dialog"
			:aria-modal="container === 'sheet' ? 'true' : undefined"
			:aria-label="__('Choose a period')"
			:class="`stempelwerk-import__period-${container}`"
			v-show="open"
			@keydown="on_panel_key"
			@focusout="on_focus_out"
		>
			<div v-if="choices.length" class="stempelwerk-import__quick" role="group" :aria-label="__('Quick choice')">
				<button
					v-for="choice in choices"
					:key="choice.key"
					type="button"
					class="btn btn-sm"
					:class="choice.selected ? 'btn-primary' : 'btn-default'"
					:aria-pressed="choice.selected ? 'true' : 'false'"
					@click="choose(choice.period)"
				>{{ choice.label }}</button>
			</div>

			<div class="stempelwerk-import__year">
				<button type="button" class="btn btn-default btn-sm" :aria-label="__('Previous year')" :disabled="!steps.previous || undefined" @click="step_year(-1)">
					<span aria-hidden="true">‹</span>
				</button>
				<h3 :id="year_id">{{ shown }}</h3>
				<button type="button" class="btn btn-default btn-sm" :aria-label="__('Next year')" :disabled="!steps.next || undefined" @click="step_year(1)">
					<span aria-hidden="true">›</span>
				</button>
			</div>
			<!-- Rows of four for a screen reader; how many stand beside each other is the style's (display: contents). -->
			<div ref="grid" class="stempelwerk-import__months" role="grid" :aria-labelledby="year_id" @keydown="on_month_key">
				<div v-for="row in 3" :key="row" role="row" class="stempelwerk-import__months-row">
					<div
						v-for="entry in months.slice((row - 1) * 4, row * 4)"
						:key="entry.month.slice(5)"
						role="gridcell"
						:aria-selected="entry.selected ? 'true' : 'false'"
					>
						<button
							type="button"
							class="btn btn-sm stempelwerk-import__month"
							:class="[entry.selected ? 'btn-primary' : 'btn-default', { 'stempelwerk-import__month--running': entry.running }]"
							:tabindex="entry === months[stop] ? 0 : -1"
							:aria-label="entry.running ? __('{0}, current month', [entry.label]) : entry.label"
							:disabled="entry.disabled || undefined"
							@focus="stop_at = months.indexOf(entry)"
							@click="choose({ month: entry.month })"
						>{{ entry.name }}</button>
					</div>
				</div>
			</div>

			<fieldset class="stempelwerk-import__range">
				<legend>{{ __("Custom range") }}</legend>
				<div class="stempelwerk-import__range-fields">
					<template v-if="native">
						<label>{{ __("From") }} <input v-model="first" type="date" class="form-control" /></label>
						<label>{{ __("To") }} <input v-model="last" type="date" class="form-control" /></label>
					</template>
					<template v-else>
						<div ref="first_field"></div>
						<div ref="last_field"></div>
					</template>
				</div>
				<p v-if="range_error" class="stempelwerk-import__range-error" role="alert">{{ range_error }}</p>
				<div class="stempelwerk-import__range-actions">
					<button type="button" class="btn btn-default btn-sm" @click="close(true)">{{ __("Cancel") }}</button>
					<button type="button" class="btn btn-primary btn-sm" @click="apply_range">{{ __("Apply") }}</button>
				</div>
			</fieldset>
		</div>
	</div>
</template>

<script setup>
// The period picker: the previous and next period, the period shown, and in a popover (from 768 pixels) or a modal
// bottom sheet (below) the quick choice, the months of a year and a custom range. Every change goes through the
// store, which keeps the URL, the totals and the list in step. What there is to choose and where the keys move is
// decided in period_picker.js. The date fields are the desk's own Date controls, made through the adapter in
// date_control.js; outside the desk the browser's date input stands in for them.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { DATE_CONTROL_KEY, create_date_control, in_date_picker } from "../date_control.js";
import { desk_locale } from "../format.js";
import { layout_traits } from "../layout.js";
import {
	desk_names,
	month_key,
	parse_range,
	period_label,
	quick_choices,
	shown_year,
	start_month,
	step_labels,
	year_months,
	year_steps,
} from "../period_picker.js";
import { site_today } from "../route.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const make_date_control = inject(DATE_CONTROL_KEY, create_date_control);
const state = store.state;
const panel_id = "stempelwerk-import-period-panel";
const year_id = "stempelwerk-import-period-year";

const root = ref(null);
const trigger = ref(null);
const panel = ref(null);
const grid = ref(null);
const first_field = ref(null);
const last_field = ref(null);
const open = ref(false);
const native = ref(false);
const first = ref("");
const last = ref("");
const range_error = ref("");
// The year a person went to and the month the focus stands on there; null while the period shown decides.
const year = ref(null);
const stop_at = ref(null);
// The day of the site, read again whenever the picker opens, so a page left open over midnight does not keep it.
const today = ref(site_today(globalThis.frappe));
let controls = null;

const container = computed(() => {
	const traits = layout_traits(props.layout);
	return traits ? traits.container : "popover";
});
const labels = computed(() => step_labels(state.route.period));
const shown = computed(() => year.value ?? shown_year(state.route.period, today.value) ?? new Date().getFullYear());
const steps = computed(() => year_steps(shown.value, state.route.period, today.value));
const months = computed(() => year_months(shown.value, state.route.period, today.value, desk_locale()));
const stop = computed(() => stop_at.value ?? start_month(months.value));
const choices = computed(() => quick_choices(state.route.period, today.value));
// A month by name in the desk's language, a range in the user's date format (period_picker.js, desk_names).
const label = computed(() => period_label(state.route.period, desk_names()));

function make_controls() {
	if (controls || native.value) return;
	const from = make_date_control(first_field.value, {
		label: __("From"),
		fieldname: "first",
		value: first.value,
		on_change: (value) => (first.value = value),
	});
	if (!from) {
		native.value = true;
		return;
	}
	const to = make_date_control(last_field.value, {
		label: __("To"),
		fieldname: "last",
		value: last.value,
		on_change: (value) => (last.value = value),
	});
	controls = [from, to];
}

function focus_month(index) {
	const button = grid.value && grid.value.querySelectorAll("button")[index];
	if (button) button.focus();
}

async function show() {
	const period = state.route.period || {};
	first.value = period.first || "";
	last.value = period.last || "";
	range_error.value = "";
	today.value = site_today(globalThis.frappe);
	year.value = null;
	stop_at.value = null;
	open.value = true;
	await nextTick();
	make_controls();
	if (controls) {
		controls[0].set(first.value);
		controls[1].set(last.value);
	}
	focus_month(stop.value);
}

// Closes the panel; the focus goes back to the button that opened it unless the person clicked elsewhere.
function close(return_focus) {
	if (!open.value) return;
	open.value = false;
	if (return_focus && trigger.value) trigger.value.focus();
}

function toggle() {
	if (open.value) close(true);
	else show();
}

function choose(period) {
	store.change_period(period);
	close(true);
}

// Another year in the same picker, said aloud, since only the heading changes. A button that has come to the last
// year hands the focus on to the months, or it would be lost.
async function step_year(step) {
	if (!(step < 0 ? steps.value.previous : steps.value.next)) return false;
	year.value = shown.value + step;
	stop_at.value = null;
	store.announce(String(year.value));
	const pressed = document.activeElement;
	await nextTick();
	if (pressed && pressed.disabled) focus_month(stop.value);
	return true;
}

function apply_range() {
	// The fields are asked themselves: a day typed and confirmed with Enter has not been reported yet.
	const days = controls ? controls.map((control) => control.get()) : [first.value, last.value];
	const result = parse_range(...days);
	if (result.error) {
		range_error.value = result.error;
		return;
	}
	store.change_period(result.period);
	close(true);
}

// The arrows, Home and End move in the months; Page Up and Page Down go to the same month of another year, or to the
// last one that can be chosen there.
async function on_month_key(event) {
	if (event.altKey || event.ctrlKey || event.metaKey) return;
	const index = stop.value;
	if (event.key === "PageUp" || event.key === "PageDown") {
		event.preventDefault();
		if (!(await step_year(event.key === "PageUp" ? -1 : 1))) return;
		focus_month(months.value[index].disabled ? month_key("End", index, 1, months.value) : index);
		return;
	}
	const columns = window.getComputedStyle(grid.value).gridTemplateColumns.split(" ").length;
	const target = month_key(event.key, index, columns, months.value);
	if (target !== null) focus_month(target);
	if (target !== null || event.key.startsWith("Arrow")) event.preventDefault();
}

// The focus has moved on to the page behind the popover, which closes instead of covering it.
function on_focus_out(event) {
	const next = event.relatedTarget;
	if (container.value === "popover" && next && !root.value.contains(next) && !in_date_picker(next)) close(false);
}

// Esc closes and returns the focus, Enter in a field takes the range; in the modal sheet Tab stays inside it.
function on_panel_key(event) {
	if (event.key === "Escape") {
		event.stopPropagation();
		close(true);
		return;
	}
	if (event.key === "Enter" && event.target.matches("input")) {
		event.preventDefault();
		apply_range();
		return;
	}
	if (event.key !== "Tab" || container.value !== "sheet") return;
	const focusable = [...panel.value.querySelectorAll("button, input, select, textarea, [tabindex='0']")].filter(
		(element) => !element.disabled && element.tabIndex >= 0
	);
	const first_element = focusable[0];
	const last_element = focusable[focusable.length - 1];
	if (event.shiftKey && document.activeElement === first_element) {
		event.preventDefault();
		last_element.focus();
	} else if (!event.shiftKey && document.activeElement === last_element) {
		event.preventDefault();
		first_element.focus();
	}
}

// A click outside the popover closes it, as the desk's own popovers do; the calendar of a field belongs to it.
function on_pointer(event) {
	if (open.value && root.value && !root.value.contains(event.target) && !in_date_picker(event.target)) close(false);
}

watch(container, () => close(false));

onMounted(() => {
	document.addEventListener("pointerdown", on_pointer);
});

onBeforeUnmount(() => {
	document.removeEventListener("pointerdown", on_pointer);
	if (controls) controls.forEach((control) => control.destroy());
});
</script>

<style>
.stempelwerk-import__period {
	position: relative;
	display: flex;
	align-items: center;
	gap: 4px;
}

.stempelwerk-import__period-label {
	min-width: 152px;
	font-weight: 600;
}

/* The width and height of the picker it stands for, so nothing moves once the period is known; no shimmer. */
.stempelwerk-import__period-skeleton {
	display: block;
	width: 216px;
	height: 28px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
}

.stempelwerk-import--mobile .stempelwerk-import__period-skeleton,
.stempelwerk-import--tablet .stempelwerk-import__period-skeleton {
	height: 44px;
}

.stempelwerk-import__period-popover,
.stempelwerk-import__period-sheet {
	z-index: 1030;
	display: grid;
	gap: 12px;
	padding: 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	color: var(--text-color);
}

/* The keyframes of the popover and the sheet are those of the customer filter (CustomerFilter.vue). */
.stempelwerk-import__period-popover {
	position: absolute;
	top: calc(100% + 4px);
	left: 0;
	width: 360px;
	border-radius: var(--border-radius-lg);
	animation: stempelwerk-import-fade var(--stempelwerk-import-duration-medium) var(--stempelwerk-import-ease);
}

.stempelwerk-import__period-sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	max-height: 80vh;
	overflow-y: auto;
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
	border-radius: var(--border-radius-lg) var(--border-radius-lg) 0 0;
	animation: stempelwerk-import-sheet var(--stempelwerk-import-duration-long) var(--stempelwerk-import-ease);
}

.stempelwerk-import__period-backdrop {
	position: fixed;
	inset: 0;
	z-index: 1029;
	background: var(--text-color);
	opacity: 0.32;
}

.stempelwerk-import__quick {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}

.stempelwerk-import__year {
	display: flex;
	align-items: center;
	justify-content: space-between;
}

.stempelwerk-import__year h3 {
	margin: 0;
	font-size: var(--text-base);
	font-weight: 600;
}

/* Four months a row, three on a screen narrower than 360 pixels, all cells alike and every name on one line. */
.stempelwerk-import__months {
	display: grid;
	grid-template-columns: repeat(4, minmax(72px, 1fr));
	gap: 4px;
}

@media (max-width: 359px) {
	.stempelwerk-import__months {
		grid-template-columns: repeat(3, minmax(72px, 1fr));
	}
}

.stempelwerk-import__months-row {
	display: contents;
}

.stempelwerk-import__month {
	position: relative;
	width: 100%;
	height: 32px;
	white-space: nowrap;
}

/* The running month: a dot below its name, which the label says as well. */
.stempelwerk-import__month--running::after {
	position: absolute;
	bottom: 3px;
	left: calc(50% - 2px);
	width: 4px;
	height: 4px;
	border-radius: 50%;
	background: currentColor;
	content: "";
}

.stempelwerk-import__range {
	display: grid;
	gap: 8px;
	min-width: 0;
	margin: 0;
	padding: 12px 0 0;
	border: 0;
	border-top: 1px solid var(--border-color);
}

.stempelwerk-import__range-fields {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
	gap: 8px;
}

.stempelwerk-import__range-fields label {
	margin: 0;
	font-size: var(--text-sm);
}

/* The Date control of the desk as it stands in a form, without the room a form leaves below a field. */
.stempelwerk-import__range-fields :is(.form-group, .frappe-control) {
	max-width: none;
	margin: 0;
	padding: 0;
}


.stempelwerk-import__range legend {
	float: left;
	margin-bottom: 0;
	font-size: var(--text-sm);
	font-weight: 600;
	color: var(--text-color);
	border: 0;
}

.stempelwerk-import__range-error {
	margin: 0;
	font-size: var(--text-sm);
	color: var(--text-color);
}

.stempelwerk-import__range-actions {
	display: flex;
	justify-content: flex-end;
	gap: 8px;
}
</style>
