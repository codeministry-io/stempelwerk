<template>
	<div
		ref="root"
		class="stempelwerk-dashboard"
		:class="layout ? `stempelwerk-dashboard--${layout}` : ''"
		:data-layout="layout || undefined"
		:data-view="view"
		:aria-busy="state.refreshing ? 'true' : 'false'"
		:style="motion_properties(reduced)"
	>
		<!-- One polite live region for the whole page: the fetch and what could not be loaded announce through it. -->
		<p class="stempelwerk-dashboard__unseen" role="status" aria-live="polite" aria-atomic="true">{{ state.announcement }}</p>

		<template v-if="layout">
			<section v-if="notice" class="stempelwerk-dashboard__card stempelwerk-dashboard__notice" data-notice>
				<span class="indicator red" aria-hidden="true"></span>
				<div class="stempelwerk-dashboard__text">
					<h2 class="stempelwerk-dashboard__heading" tabindex="-1">{{ notice.heading }}</h2>
					<p class="stempelwerk-dashboard__below">{{ notice.text }}</p>
				</div>
				<button type="button" class="btn btn-default btn-sm" data-retry="all" :aria-busy="state.refreshing ? 'true' : 'false'" @click="try_again">{{ __("Try again") }}</button>
			</section>

			<FirstSteps v-if="view === 'first_steps'" />
			<template v-else>
				<div v-if="choice" class="stempelwerk-dashboard__choice"><CompanyFilter :store="store" :layout="layout" scope="dashboard" /></div>
				<StatusBlock :layout="layout" />
				<div class="stempelwerk-dashboard__tiles" role="group" :aria-label="__('Figures of the import')">
					<FigureTile v-for="tile in figures" :key="tile.key" :tile="tile" />
				</div>
			</template>
		</template>
	</div>
</template>

<script setup>
// The shell of the dashboard: its live region, the one notice for what could not be loaded, and below it either the
// first steps or the choice of the company, the status of the import and the four tiles. What is shown is decided in dashboard.js; which width
// it has follows the page's own element, with the steps of the import overview (layout.js). The shell also fills the
// head of the desk's page: the way to the import overview as its primary action and the menu (menu.js).
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import CompanyFilter from "../import/components/CompanyFilter.vue";
import { chooses_company } from "../import/connections.js";
import { desk_locale, desk_numbers } from "../import/format.js";
import { layout_for, watch_width } from "../import/layout.js";
import { motion_properties, watch_reduced_motion } from "../import/motion.js";
import FigureTile from "./FigureTile.vue";
import FirstSteps from "./FirstSteps.vue";
import StatusBlock from "./StatusBlock.vue";
import { IMPORT_ROUTE, dashboard_view, load_notice, tiles } from "./dashboard.js";
import { dashboard_menu_items } from "./menu.js";
import { PAGE_KEY, STORE_KEY } from "./store.js";

const props = defineProps({
	// The layout to start with, for a renderer that cannot measure; in the desk the width decides at once.
	initial_layout: { type: String, default: null },
});

const store = inject(STORE_KEY);
const state = store.state;
// The desk's page object, for its primary action and its menu; null outside the desk.
const page = inject(PAGE_KEY, null);
const root = ref(null);
// Nothing is arranged before the width is measured, so a phone never flashes the wide grid.
const layout = ref(props.initial_layout);
const reduced = ref(false);
const stops = [];

const view = computed(() => dashboard_view(state));
const choice = computed(() => chooses_company(state));
const notice = computed(() => load_notice(state));
const figures = computed(() => tiles(state, { numbers: desk_numbers(), locale: desk_locale() }));

function try_again() {
	if (!state.refreshing) store.reload();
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

// Each item is added once, when it comes into the list, so the settings follow once the server has said that the
// user may open them (page.add_menu_item, frappe/public/js/frappe/ui/page.js at v16.61.0).
const added = new Set();
function fill_menu() {
	for (const item of dashboard_menu_items(state)) {
		if (added.has(item.key)) continue;
		added.add(item.key);
		page.add_menu_item(item.label, () => (item.href ? follow(item.href) : store.reload()), true);
	}
}

// A control that goes with its block, "Try again" with the notice or "Fetch now" with the first steps, would drop the
// focus to the top of the desk: the first heading of the page takes it.
async function keep_focus() {
	const held = root.value && root.value.contains(document.activeElement);
	await nextTick();
	if (!held || !root.value || root.value.contains(document.activeElement)) return;
	const heading = root.value.querySelector("h2");
	if (heading) heading.focus();
}

onMounted(() => {
	if (page && typeof page.set_primary_action === "function") page.set_primary_action(__("Open import overview"), () => follow(IMPORT_ROUTE));
	if (page && typeof page.add_menu_item === "function") {
		fill_menu();
		stops.push(watch(() => dashboard_menu_items(state).map((item) => item.key).join(), fill_menu));
	}
	stops.push(watch([view, () => Boolean(notice.value)], keep_focus, { flush: "pre" }));
	stops.push(
		watch_width(root.value.parentElement || root.value, (width) => {
			const next = layout_for(width);
			if (next) layout.value = next;
		})
	);
	stops.push(watch_reduced_motion((value) => (reduced.value = value)));
});

onBeforeUnmount(() => stops.forEach((stop) => stop()));
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. The desk gives .page-body no
   padding (page.scss at v16.61.0), so the page keeps its own distance from the edge. The durations and the easing
   come from motion.js of the import overview as custom properties set on this element. */
.stempelwerk-dashboard {
	--stempelwerk-dashboard-accent: var(--primary);
	display: grid;
	gap: var(--margin-md);
	min-width: 0;
	padding: var(--padding-md) var(--padding-lg) var(--padding-xl);
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
}

.stempelwerk-dashboard--mobile {
	padding: var(--padding-sm) var(--padding-md) var(--padding-lg);
}

/* The desk keeps --primary as the dark ink of its light theme in dark, where a ring in it cannot be seen. */
[data-theme="dark"] .stempelwerk-dashboard {
	--stempelwerk-dashboard-accent: var(--ink-gray-9, var(--text-color));
}

/* A visible focus ring; the class is doubled to outweigh the desk's reset of the outline of its controls. */
.stempelwerk-dashboard.stempelwerk-dashboard :focus-visible {
	outline: 2px solid var(--stempelwerk-dashboard-accent);
	outline-offset: 2px;
}

/* Below 1200 pixels every control is a 44 px touch target. */
.stempelwerk-dashboard.stempelwerk-dashboard--mobile .btn,
.stempelwerk-dashboard.stempelwerk-dashboard--tablet .btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 44px;
	min-height: 44px;
}

.stempelwerk-dashboard .btn[aria-disabled="true"] {
	cursor: default;
	opacity: 0.6;
}

/* The desk colours the dot of a bare .indicator in dark with the dark background of a pill; the page keeps the light
   theme's choice in both, as the import overview does. */
html .stempelwerk-dashboard .indicator.green::before {
	background: var(--text-on-green);
}

html .stempelwerk-dashboard .indicator.orange::before {
	background: var(--text-on-orange);
}

html .stempelwerk-dashboard .indicator.gray::before {
	background: var(--text-on-gray);
}

html .stempelwerk-dashboard .indicator.red::before {
	background: var(--text-on-red);
}

html .stempelwerk-dashboard .indicator.blue::before {
	background: var(--text-on-blue);
}

/* A dot stands alone before its text and never gives way to it. */
.stempelwerk-dashboard .indicator {
	display: inline-flex;
	flex: none;
}

.stempelwerk-dashboard .indicator::before {
	flex: none;
	margin: 0;
}

.stempelwerk-dashboard__unseen {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}

.stempelwerk-dashboard__card {
	min-width: 0;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-dashboard__choice {
	display: flex;
	min-width: 0;
}

.stempelwerk-dashboard__notice {
	display: flex;
	align-items: center;
	gap: var(--margin-md);
	padding: var(--padding-md);
}

.stempelwerk-dashboard--mobile .stempelwerk-dashboard__choice {
	display: flex;
	min-width: 0;
}

.stempelwerk-dashboard__notice {
	flex-wrap: wrap;
}

.stempelwerk-dashboard__text {
	flex: 1 1 0;
	min-width: 0;
}

.stempelwerk-dashboard__heading {
	margin: 0;
	color: var(--text-color);
	font-size: var(--text-base);
	font-weight: 600;
	line-height: 1.4;
	letter-spacing: normal;
}

/* Text below 14 px in the muted ink is set in weight, or its contrast is too thin in the light theme. */
.stempelwerk-dashboard__below {
	margin: 0;
	color: var(--text-muted);
	font-size: var(--text-sm);
	font-weight: 600;
	line-height: 1.4;
	overflow-wrap: anywhere;
}

.stempelwerk-dashboard__tiles {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: var(--margin-md);
}

.stempelwerk-dashboard--tablet .stempelwerk-dashboard__tiles {
	grid-template-columns: repeat(2, minmax(0, 1fr));
}

.stempelwerk-dashboard--desktop .stempelwerk-dashboard__tiles {
	grid-template-columns: repeat(4, minmax(0, 1fr));
}

/* A shape in the place of a text that is on its way; it shows only once the waiting is worth a word. */
.stempelwerk-dashboard__shape {
	display: block;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-dashboard-appear 1ms linear 300ms forwards;
}

@keyframes stempelwerk-dashboard-appear {
	to {
		opacity: 1;
	}
}
</style>
