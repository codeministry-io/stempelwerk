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
		>
			<ul class="stempelwerk-import__months" :aria-label="__('Months')" @keydown="on_month_key">
				<li v-for="entry in months" :key="entry.month">
					<button
						type="button"
						class="btn btn-sm"
						:class="entry.current ? 'btn-primary' : 'btn-default'"
						:aria-pressed="entry.current ? 'true' : 'false'"
						@click="choose(entry.month)"
					>{{ month_name(entry.month) }}</button>
				</li>
			</ul>

			<fieldset class="stempelwerk-import__range">
				<legend>{{ __("Custom range") }}</legend>
				<template v-if="native">
					<label>{{ __("From") }} <input v-model="first" type="date" class="form-control" /></label>
					<label>{{ __("To") }} <input v-model="last" type="date" class="form-control" /></label>
				</template>
				<template v-else>
					<div ref="first_field"></div>
					<div ref="last_field"></div>
				</template>
				<p v-if="range_error" class="stempelwerk-import__range-error" role="alert">{{ range_error }}</p>
				<div class="stempelwerk-import__range-actions">
					<button type="button" class="btn btn-default btn-sm" @click="close(true)">{{ __("Close") }}</button>
					<button type="button" class="btn btn-primary btn-sm" @click="apply_range">{{ __("Apply") }}</button>
				</div>
			</fieldset>
		</div>
	</div>
</template>

<script setup>
// The period picker: the previous and next period, the period shown, and a list of months with a custom range in
// a popover (from 768 pixels) or a modal bottom sheet (below). Every change goes through the store, which keeps
// the URL, the totals and the list in step. The date fields are the desk's own Date controls, made through the adapter
// in date_control.js; outside the desk the browser's date input stands in for them.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { move_focus } from "../customer_filter.js";
import { DATE_CONTROL_KEY, create_date_control } from "../date_control.js";
import { layout_traits } from "../layout.js";
import { desk_names, month_list, parse_range, period_label, step_labels } from "../period_picker.js";
import { site_today } from "../route.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const make_date_control = inject(DATE_CONTROL_KEY, create_date_control);
const state = store.state;
const panel_id = "stempelwerk-import-period-panel";

const root = ref(null);
const trigger = ref(null);
const panel = ref(null);
const month_list_element = ref(null);
const first_field = ref(null);
const last_field = ref(null);
const open = ref(false);
const native = ref(false);
const first = ref("");
const last = ref("");
const range_error = ref("");
let controls = null;

const container = computed(() => {
	const traits = layout_traits(props.layout);
	return traits ? traits.container : "popover";
});
const labels = computed(() => step_labels(state.route.period));
const months = computed(() => month_list(state.route.period, site_today(globalThis.frappe)));

// A month by name in the desk's language, a range in the user's date format (period_picker.js, desk_names).
function month_name(month) {
	return desk_names().month_name(month);
}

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

function month_buttons() {
	return month_list_element.value ? [...month_list_element.value.querySelectorAll("button")] : [];
}

async function show() {
	const period = state.route.period || {};
	first.value = period.first || "";
	last.value = period.last || "";
	range_error.value = "";
	open.value = true;
	await nextTick();
	make_controls();
	if (controls) {
		controls[0].set(first.value);
		controls[1].set(last.value);
	}
	const buttons = month_buttons();
	const pressed = buttons.find((button) => button.getAttribute("aria-pressed") === "true");
	(pressed || buttons[0] || panel.value).focus();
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

function choose(month) {
	store.change_period({ month });
	close(true);
}

function apply_range() {
	const result = parse_range(first.value, last.value);
	if (result.error) {
		range_error.value = result.error;
		return;
	}
	store.change_period(result.period);
	close(true);
}

// ↑/↓, Home and End move between the months, as in every list of the page.
function on_month_key(event) {
	const buttons = month_buttons();
	const target = move_focus(event.key, buttons.indexOf(document.activeElement), buttons.length);
	if (target === null) return;
	event.preventDefault();
	buttons[target].focus();
}

// Esc closes and returns the focus; in the modal sheet Tab stays inside it.
function on_panel_key(event) {
	if (event.key === "Escape") {
		event.stopPropagation();
		close(true);
		return;
	}
	if (event.key !== "Tab" || container.value !== "sheet") return;
	const focusable = [...panel.value.querySelectorAll("button, input, select, textarea, [tabindex='0']")].filter(
		(element) => !element.disabled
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

// A click outside the popover closes it, as the desk's own popovers do.
function on_pointer(event) {
	if (open.value && root.value && !root.value.contains(event.target)) close(false);
}

watch(container, () => close(false));

onMounted(() => {
	month_list_element.value = panel.value && panel.value.querySelector(".stempelwerk-import__months");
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
	width: 336px;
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

.stempelwerk-import__months {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr));
	gap: 4px;
	margin: 0;
	padding: 0;
	list-style: none;
}

.stempelwerk-import__period-sheet .stempelwerk-import__months {
	grid-template-columns: repeat(2, minmax(0, 1fr));
}

.stempelwerk-import__months .btn {
	width: 100%;
}

.stempelwerk-import__range {
	display: grid;
	gap: 8px;
	margin: 0;
	padding: 0;
	border: 0;
}

.stempelwerk-import__range legend {
	margin-bottom: 4px;
	font-size: var(--text-sm);
	color: var(--text-muted);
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
