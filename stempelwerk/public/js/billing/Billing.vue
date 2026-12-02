<template>
	<div
		ref="root"
		class="stempelwerk-billing"
		:class="layout_class(layout)"
		:data-layout="layout || undefined"
		:aria-busy="state.loading ? 'true' : 'false'"
		:style="motion_properties(reduced)"
	>
		<!-- One polite live region for the whole page: the fetch, the sums and the batch announce through it. -->
		<p class="stempelwerk-billing__announcer" role="status" aria-live="polite" aria-atomic="true">
			{{ state.announcement }}
		</p>

		<!-- Every layout gets the same regions; only where it puts them differs (layouts/). -->
		<component :is="arrangement" v-if="arrangement" :layout="layout" :ready="!replaces_workspace(state)">
			<!-- The period picker and the fetch stay in every state but "no access" (states.js, keeps). -->
			<template #toolbar>
				<template v-if="keeps_toolbar">
					<PeriodPicker :layout="layout" />
					<FetchStatus :layout="layout" />
					<ShortcutHelp />
				</template>
			</template>

			<template #states><States /></template>

			<template #customers><CustomerList :layout="layout" /></template>
			<!-- The pinned "entries without a customer" have no invoice: no options, preview or sums for them. -->
			<template #options><OptionsBar v-if="!unassigned" :layout="layout" /></template>
			<template #entries><EntryList :layout="layout" /></template>
			<template #preview><InvoicePreview v-if="!unassigned" :layout="layout" /></template>
			<template #summary><SummaryBar v-if="!unassigned" :layout="layout" /></template>
		</component>
		<BatchDialog part="dialog" :layout="layout" />
	</div>
</template>

<script setup>
// The shell of the billing page: its live region, the states of the whole page and the regions every layout gets.
// Which layout arranges them follows the width of the page's element (layout.js), not that of the window; the
// layouts under layouts/ decide where each region sits and implement none of them.
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import BatchDialog from "./components/BatchDialog.vue";
import ShortcutHelp from "./components/ShortcutHelp.vue";
import States from "./components/States.vue";
import { FOCUSABLE } from "./dialog.js";
import { PAGE_KEY, bind_keyboard, command_for, focus_where, region_index, run_command } from "./keyboard.js";
import { is_unassigned } from "./route.js";
import { page_state, replaces_workspace } from "./states.js";
import CustomerList from "./components/CustomerList.vue";
import EntryList from "./components/EntryList.vue";
import FetchStatus from "./components/FetchStatus.vue";
import InvoicePreview from "./components/InvoicePreview.vue";
import OptionsBar from "./components/OptionsBar.vue";
import PeriodPicker from "./components/PeriodPicker.vue";
import SummaryBar from "./components/SummaryBar.vue";
import { layout_class, layout_for, layout_traits, watch_width } from "./layout.js";
import DesktopLayout from "./layouts/DesktopLayout.vue";
import MobileLayout from "./layouts/MobileLayout.vue";
import TabletLayout from "./layouts/TabletLayout.vue";
import { motion_properties, watch_reduced_motion } from "./motion.js";
import { STORE_KEY } from "./store.js";

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const layout = ref(null);
// Whether the person asked the system for reduced motion; the root then carries zero durations for every
// component (motion.js).
const reduced = ref(false);
let stop_watching = () => {};
let stop_watching_motion = () => {};

const ARRANGEMENTS = { mobile: MobileLayout, tablet: TabletLayout, desktop: DesktopLayout };
// Nothing is arranged before the width is measured, so a phone never flashes the three columns.
const arrangement = computed(() => (layout_traits(layout.value) ? ARRANGEMENTS[layout.value] : null));

// The period as a person reads it: the month by name in the desk's language, a range in the user's date format.
const period_label = computed(() => {
	const period = state.route.period;
	if (!period) return "";
	if (period.month) return window.moment ? window.moment(period.month, "YYYY-MM").format("MMMM YYYY") : period.month;
	const user = (day) => (window.frappe && frappe.datetime ? frappe.datetime.str_to_user(day) : day);
	return __("{0} to {1}", [user(period.first), user(period.last)]);
});

const keeps_toolbar = computed(() => page_state(state).keeps.length > 0);
const unassigned = computed(() => is_unassigned(state.route));
// The desk's page object, for listing the shortcuts in its dialog; absent outside the desk.
const page = inject(PAGE_KEY, null);
let stop_keys = () => {};

// The desktop opens the first ready customer once the page has loaded (store.open_default_customer).
watch(
	() => [layout.value, state.status],
	([value]) => store.open_default_customer(value)
);

// The regions F6 moves between, in the order they are shown: the toolbar, the customers, the entries, the preview.
const REGIONS = '.stempelwerk-billing__toolbar, nav, .stempelwerk-billing__detail, aside, .stempelwerk-billing__level';

function shown(element) {
	return element.offsetParent !== null;
}

const helpers = {
	focus_region(step) {
		const regions = [...root.value.querySelectorAll(REGIONS)].filter(shown);
		const current = regions.findIndex((region) => region.contains(document.activeElement));
		const index = region_index(current, regions.length, step);
		if (index === null) return false;
		const region = regions[index];
		// The roving item of a list is the one with tabindex 0; else the first control; else the region itself.
		const target =
			region.querySelector('[role="option"][tabindex="0"], [role="row"][tabindex="0"]') || region.querySelector(FOCUSABLE);
		if (target) target.focus();
		else {
			region.setAttribute("tabindex", "-1");
			region.focus();
		}
		return true;
	},
	focus_filter() {
		const field = root.value.querySelector('nav input[type="search"]');
		if (field) field.focus();
		return Boolean(field);
	},
	period_label: () => period_label.value,
	// The entry row holding the focus, for X, U and M without a selection (keyboard.js, acting_on).
	focused_entry() {
		const active = document.activeElement;
		const row = active && active.closest ? active.closest('[role="row"][data-key]') : null;
		return row && root.value.contains(row) ? row.dataset.key : null;
	},
};

function on_key(event) {
	// The desk keeps the page while another one is shown; it acts only while it is visible.
	if (!root.value || !shown(root.value)) return;
	const open = globalThis.cur_dialog && globalThis.cur_dialog.display;
	const command = command_for(event, focus_where(event.target, open));
	if (!command) return;
	event.preventDefault();
	run_command(command, store, helpers);
}

onMounted(() => {
	const element = root.value.parentElement || root.value;
	stop_watching = watch_width(element, (width) => {
		const next = layout_for(width);
		if (next) layout.value = next;
	});
	stop_watching_motion = watch_reduced_motion((value) => (reduced.value = value));
	const desk = globalThis.frappe && globalThis.frappe.ui ? globalThis.frappe.ui.keys : null;
	stop_keys = bind_keyboard({ keys: desk, page, target: window, on_key });
});

onBeforeUnmount(() => {
	stop_watching();
	stop_watching_motion();
	stop_keys();
});
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. */
/* The easing and the durations come from motion.js as custom properties set on this element. */
.stempelwerk-billing {
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
	min-width: 0;
}

/* The ring design.md asks for ("Barrierefreiheit": 2 px in --primary, 2 px apart) on everything that can hold the
   focus, a heading focused by script included; the desk's own --focus-default shadow on its controls stays too.
   The root's class is doubled on purpose: the desk resets the outline of its native controls with rules such as
   "input[type=radio]:focus" (one attribute, one pseudo-class, one element), which outweigh a single class with
   :focus-visible, so the reason radios of the exclusion held the focus with no ring at all. Every other control of
   the page (the checkbox of a row, the rounding radios, the tabs, the filter chips) is a real button that carries
   its own focus, so the same rule reaches all of them and no ring has to be drawn on a label instead. */
.stempelwerk-billing.stempelwerk-billing :focus-visible {
	outline: 2px solid var(--primary);
	outline-offset: 2px;
}

/* Below 1200 pixels every control of the page is a 44 px touch target (design.md, "Fokus und Touch"); the desk's
   btn-xs and btn-sm keep their look, only their hit area grows. The desktop keeps the desk's sizes and the 24 px
   minimum the components set for it. The root's class is doubled on purpose: those component rules
   (".stempelwerk-billing__entry-actions .btn", ".stempelwerk-billing__state-actions .btn") have the same
   specificity as a single class here and come later in the bundle, so they used to win and left the buttons of the
   entry rows and of the states at 27 to 29 px. */
.stempelwerk-billing.stempelwerk-billing--mobile :is(.btn, a[href]),
.stempelwerk-billing.stempelwerk-billing--tablet .btn {
	display: inline-flex;
	align-items: center;
	min-height: 44px;
}

.stempelwerk-billing.stempelwerk-billing--mobile .btn,
.stempelwerk-billing.stempelwerk-billing--tablet .btn {
	justify-content: center;
	min-width: 44px;
}

.stempelwerk-billing.stempelwerk-billing--mobile :is(input.form-control, select.form-control) {
	min-height: 44px;
}

/* The desk colours the dot of a bare .indicator in dark with --bg-<colour> (desk/dark.scss at v16.61.0), the dark
   background of a pill, which all but vanishes on the dark page; its light theme uses --text-on-<colour>
   (common/indicator.scss). The page keeps the light theme's choice in both, which holds its contrast in dark. The
   "html" in front outweighs the desk's ".indicator.<colour>::before" without depending on the order of loading. */
html .stempelwerk-billing .indicator.green::before {
	background: var(--text-on-green);
}

html .stempelwerk-billing .indicator.orange::before {
	background: var(--text-on-orange);
}

html .stempelwerk-billing .indicator.red::before {
	background: var(--text-on-red);
}

html .stempelwerk-billing .indicator.blue::before {
	background: var(--text-on-blue);
}

html .stempelwerk-billing .indicator.gray::before {
	background: var(--text-on-gray);
}

html .stempelwerk-billing .indicator.yellow::before {
	background: var(--text-on-yellow);
}

.stempelwerk-billing__announcer {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}

.stempelwerk-billing__toolbar {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
	margin-bottom: 12px;
}

.stempelwerk-billing__states:empty {
	display: none;
}

.stempelwerk-billing__skeleton {
	display: grid;
	gap: 8px;
}

/* The skeleton shows only after 300 ms, so a quick answer never flashes it; it does not shimmer. */
.stempelwerk-billing__skeleton-row {
	height: 56px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-billing-appear 1ms linear 300ms forwards;
}

.stempelwerk-billing__notice {
	padding: 24px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-billing__notice-title,
.stempelwerk-billing__customer {
	margin: 0 0 8px;
	font-size: var(--text-lg);
	color: var(--text-color);
}

.stempelwerk-billing__actions,
.stempelwerk-billing__inline-error {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.stempelwerk-billing__hint {
	color: var(--text-muted);
}

.stempelwerk-billing__workspace {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 12px;
}

.stempelwerk-billing__column {
	display: grid;
	align-content: start;
	gap: 12px;
	min-width: 0;
}

@keyframes stempelwerk-billing-appear {
	to {
		opacity: 1;
	}
}
</style>
