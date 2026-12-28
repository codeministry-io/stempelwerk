<template>
	<div
		ref="root"
		class="stempelwerk-import"
		:class="layout_class(layout)"
		:data-layout="layout || undefined"
		:aria-busy="state.loading || state.status === 'loading' ? 'true' : 'false'"
		:style="{ ...motion_properties(reduced), '--stempelwerk-import-head': `${head}px` }"
	>
		<!-- One polite live region for the whole page: the fetch, the list and the mapping announce through it. -->
		<p class="stempelwerk-import__announcer" role="status" aria-live="polite" aria-atomic="true">
			{{ state.announcement }}
		</p>

		<!-- Every layout gets the same regions; only how it shows them differs (layouts/). -->
		<component :is="arrangement" v-if="arrangement" :layout="layout" :ready="!view.replaces" :keeps="view.keeps">
			<template #period><PeriodPicker :layout="layout" /></template>
			<template #company><CompanyFilter :store="store" :layout="layout" /></template>
			<template #filter><CustomerFilter ref="filter" :layout="layout" /></template>
			<!-- The place of the fetch status with "Fetch now", the one action of the page. -->
			<template #fetch><FetchStatus :layout="layout" /></template>
			<!-- Below 768 pixels the help shows no button: it is an item in the menu of the page's head. -->
			<template #help><ShortcutHelp ref="help" :layout="layout" /></template>
			<template #totals><StateTotals :layout="layout" /></template>
			<template #states><States /></template>
			<!-- The list places the mapping form of the open entry: a row below it, a bottom sheet below 768 pixels. -->
			<template #entries>
				<EntryList :layout="layout">
					<template #mapping="{ entry, kind }"><MappingForm :entry="entry" :kind="kind" :layout="layout" /></template>
				</EntryList>
			</template>
		</component>
	</div>
</template>

<script setup>
// The shell of the import overview: its live region, the states of the whole page and the regions every layout
// gets. Which layout shows them follows the width of the page's element (layout.js), not that of the window; the
// layouts under layouts/ decide where each region sits and implement none of them.
//
// The shell also binds the keyboard once for the whole page (keyboard.js): it reads where the focus is, asks the
// table for the command of the key and hands it the few steps that need the page's elements. And it adds the
// items of the page to the menu of the desk's page head.
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from "vue";
import CompanyFilter from "./components/CompanyFilter.vue";
import CustomerFilter from "./components/CustomerFilter.vue";
import EntryList from "./components/EntryList.vue";
import FetchStatus from "./components/FetchStatus.vue";
import MappingForm from "./components/MappingForm.vue";
import PeriodPicker from "./components/PeriodPicker.vue";
import StateTotals from "./components/StateTotals.vue";
import ShortcutHelp from "./components/ShortcutHelp.vue";
import States from "./components/States.vue";
import { FOCUSABLE } from "./dialog.js";
import { PAGE_KEY, bind_keyboard, command_for, control_index, focus_where, region_index, row_index, run_command } from "./keyboard.js";
import { layout_class, layout_for, layout_traits, sticky_offset, watch_height, watch_width } from "./layout.js";
import DesktopLayout from "./layouts/DesktopLayout.vue";
import MobileLayout from "./layouts/MobileLayout.vue";
import TabletLayout from "./layouts/TabletLayout.vue";
import { motion_properties, watch_reduced_motion } from "./motion.js";
import { desk_names, period_label } from "./period_picker.js";
import { menu_items } from "./menu.js";
import { page_state } from "./states.js";
import { STORE_KEY } from "./store.js";

const props = defineProps({
	// The layout to start with, for a renderer that cannot measure; in the desk the width decides at once.
	initial_layout: { type: String, default: null },
});

const store = inject(STORE_KEY);
const state = store.state;
// The desk's page object, for the menu of its head and the list of its shortcuts; null outside the desk.
const page = inject(PAGE_KEY, null);
const root = ref(null);
const filter = ref(null);
const help = ref(null);
const layout = ref(props.initial_layout);
// How far the head of the desk's page covers the top of the scroller while it sticks (layout.js, sticky_offset):
// what sticks on this page starts below it, and a row scrolled to by the focus stops below both.
const head = ref(0);
// Whether the person asked the system for reduced motion; the root then carries zero durations for every
// component (motion.js).
const reduced = ref(false);
let stop_watching = () => {};
let stop_watching_motion = () => {};
let stop_watching_head = () => {};
let unbind_keyboard = () => {};
let stop_watching_menu = () => {};

const ARRANGEMENTS = { mobile: MobileLayout, tablet: TabletLayout, desktop: DesktopLayout };
// Nothing is arranged before the width is measured, so a phone never flashes the wide grid.
const arrangement = computed(() => (layout_traits(layout.value) ? ARRANGEMENTS[layout.value] : null));
// Which regions the state of the page keeps, and whether it takes the place of the list (states.js).
const view = computed(() => page_state(state));

// The entries of the list as elements, in the order shown, and the one that holds the focus or a control of
// which does.
function rows() {
	return [...root.value.querySelectorAll("[data-key]")];
}

function focused_row() {
	const element = document.activeElement;
	return element && root.value.contains(element) ? element.closest("[data-key]") : null;
}

function focus(element) {
	if (!element) return false;
	element.focus();
	return true;
}

// The steps of the keyboard that need the elements of the page (keyboard.js, run_command).
const helpers = {
	focused_entry: () => {
		const row = focused_row();
		return row ? row.dataset.key : null;
	},
	focus_entry: (key) => focus(rows().find((row) => row.dataset.key === key)),
	move_row(command) {
		const all = rows();
		const next = row_index(command, all.indexOf(focused_row()), all.length);
		return next === null ? false : focus(all[next]);
	},
	// Right goes into the link and the button of the row, left comes back to the row.
	move_control(step) {
		const row = focused_row();
		if (!row) return false;
		const controls = [...row.querySelectorAll(FOCUSABLE)];
		const next = control_index(controls.indexOf(document.activeElement), controls.length, step);
		return focus(next < 0 ? row : controls[next]);
	},
	// Enter on a row follows its link to the Timesheet, as a click on it would, so the desk routes it.
	open_entry(key) {
		const row = rows().find((each) => each.dataset.key === key);
		const link = row ? row.querySelector("a[href]") : null;
		if (!link) return false;
		link.click();
		return true;
	},
	// F6 moves between the toolbar, the totals and the list: to the entry that is the stop of the Tab key, else to
	// the first control of the region.
	focus_region(step) {
		const regions = [...root.value.querySelectorAll("[data-region]")];
		const next = region_index(regions.findIndex((region) => region.contains(document.activeElement)), regions.length, step);
		if (next === null) return false;
		return focus(regions[next].querySelector('[data-key][tabindex="0"]') || regions[next].querySelector(FOCUSABLE));
	},
	show_filter: () => Boolean(filter.value) && (filter.value.show(), true),
	show_help: () => Boolean(help.value) && (help.value.show(), true),
	period_label: () => period_label(state.route.period, desk_names()),
};

// The keys of the page. A page the desk keeps hidden hears nothing; "?" is left to the desk where it has its own
// shortcut dialog, which lists the rows of the same table.
function on_key(event) {
	const element = root.value;
	if (!element || !element.isConnected || element.offsetParent === null) return;
	const desk = globalThis.frappe && globalThis.frappe.ui ? globalThis.frappe.ui.keys : null;
	const command = command_for(event, focus_where(event.target, Boolean(document.querySelector(".modal.show"))));
	if (!command || (command === "help" && desk)) return;
	event.preventDefault();
	run_command(command, store, helpers);
}

// Follows a path of the desk as a click on a link to it would, so the desk routes it without loading anew.
function follow(href) {
	const link = document.createElement("a");
	link.href = href;
	link.hidden = true;
	document.body.appendChild(link);
	link.click();
	link.remove();
}

// The head of the desk's page this page stands in (frappe/public/js/frappe/ui/page.html at v16.61.0: ".page-head"
// is a child of the page's wrapper), or null outside the desk.
function desk_head() {
	for (let element = root.value.parentElement; element; element = element.parentElement) {
		const found = element.querySelector(":scope > .page-head");
		if (found) return found;
	}
	return null;
}

// The items of the page in the menu of the desk's page head (page.add_menu_item, frappe/public/js/frappe/ui/page.js
// :460 at v16.61.0). Which items a user gets is decided in menu.js; each is added once, when it comes into that
// list, so the settings follow once the server has said that the user may open them.
const can_add = Boolean(page) && typeof page.add_menu_item === "function";
const added = new Set();
function fill_menu() {
	if (!can_add) return;
	for (const item of menu_items(state)) {
		if (added.has(item.key)) continue;
		added.add(item.key);
		page.add_menu_item(item.label, () => (item.href ? follow(item.href) : helpers.show_help()), true);
	}
}

onMounted(() => {
	fill_menu();
	stop_watching_menu = watch(() => menu_items(state).map((item) => item.key).join(), fill_menu);
	const desk = globalThis.frappe && globalThis.frappe.ui ? globalThis.frappe.ui.keys : null;
	unbind_keyboard = bind_keyboard({ keys: desk, page, target: document, on_key });
	const above = desk_head();
	if (above) {
		stop_watching_head = watch_height(above, () => {
			head.value = sticky_offset(window.getComputedStyle(above), above.getBoundingClientRect().height);
		});
	}
	const element = root.value.parentElement || root.value;
	stop_watching = watch_width(element, (width) => {
		const next = layout_for(width);
		if (next) layout.value = next;
	});
	stop_watching_motion = watch_reduced_motion((value) => (reduced.value = value));
});

onBeforeUnmount(() => {
	stop_watching();
	stop_watching_motion();
	stop_watching_head();
	unbind_keyboard();
	stop_watching_menu();
});
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. */
/* The easing and the durations come from motion.js as custom properties set on this element. */
/* What marks the focus and what is pressed. The desk defines --primary once, as the dark ink of its light theme,
   and keeps it in dark (desk.bundle.css at v16.61.0), where a ring or a border in it cannot be told from the page;
   so in dark the accent is the desk's strongest ink, light on dark. The desk resolves the theme on the root element
   (frappe.ui.set_theme in frappe/public/js/frappe/ui/theme_switcher.js:174-183). */
.stempelwerk-import {
	--stempelwerk-import-accent: var(--primary);
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
	min-width: 0;
	/* The desk gives the body of a page no margin (frappe/public/scss/desk/page.scss at v16.61.0), so the page sets
	   its own, in the desk's measures: 15 pixels above, 20 at the sides and 30 below. */
	padding: var(--padding-md) var(--padding-lg) var(--padding-xl);
}

/* Below 768 pixels: 7 pixels above, 15 at the sides and 20 below. */
.stempelwerk-import--mobile {
	padding: var(--padding-sm) var(--padding-md) var(--padding-lg);
}

[data-theme="dark"] .stempelwerk-import {
	--stempelwerk-import-accent: var(--ink-gray-9, var(--text-color));
}

/* A visible focus ring (2 px in the accent, 2 px apart) on everything that can hold the focus, a heading focused
   by script included; the desk's own --focus-default shadow on its controls stays too. The root's class is
   doubled on purpose: the desk resets the outline of its native controls with rules that outweigh a single class
   with :focus-visible. */
.stempelwerk-import.stempelwerk-import :focus-visible {
	outline: 2px solid var(--stempelwerk-import-accent);
	outline-offset: 2px;
}

/* Below 1200 pixels every control of the page is a 44 px touch target, so a finger hits it; the desk's btn-xs
   and btn-sm keep their look, only their hit area grows. From 1200 pixels the desk's sizes stand. The root's class
   is doubled so that the rules of the components, which come later in the bundle, do not win. */
.stempelwerk-import.stempelwerk-import--mobile .btn,
.stempelwerk-import.stempelwerk-import--tablet .btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 44px;
	min-height: 44px;
}

.stempelwerk-import.stempelwerk-import--mobile :is(input.form-control, select.form-control),
.stempelwerk-import.stempelwerk-import--tablet :is(input.form-control, select.form-control) {
	min-height: 44px;
}

/* The desk colours the dot of a bare .indicator in dark with --bg-<colour> (desk/dark.scss at v16.61.0), the dark
   background of a pill, which all but vanishes on the dark page; its light theme uses --text-on-<colour>
   (common/indicator.scss). The page keeps the light theme's choice in both, which holds its contrast in dark. The
   "html" in front outweighs the desk's ".indicator.<colour>::before" without depending on the order of loading. */
html .stempelwerk-import .indicator.green::before {
	background: var(--text-on-green);
}

html .stempelwerk-import .indicator.orange::before {
	background: var(--text-on-orange);
}

html .stempelwerk-import .indicator.gray::before {
	background: var(--text-on-gray);
}

html .stempelwerk-import .indicator.red::before {
	background: var(--text-on-red);
}

html .stempelwerk-import .indicator.blue::before {
	background: var(--text-on-blue);
}

.stempelwerk-import__announcer {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}
</style>
