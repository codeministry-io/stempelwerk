<template>
	<div
		ref="root"
		class="stempelwerk-import"
		:class="layout_class(layout)"
		:data-layout="layout || undefined"
		:aria-busy="state.loading || state.status === 'loading' ? 'true' : 'false'"
		:style="motion_properties(reduced)"
	>
		<!-- One polite live region for the whole page: the fetch, the list and the mapping announce through it. -->
		<p class="stempelwerk-import__announcer" role="status" aria-live="polite" aria-atomic="true">
			{{ state.announcement }}
		</p>

		<!-- Every layout gets the same regions; only how it shows them differs (layouts/). -->
		<component :is="arrangement" v-if="arrangement" :layout="layout" :ready="!view.replaces" :keeps="view.keeps">
			<template #period><PeriodPicker :layout="layout" /></template>
			<template #filter><CustomerFilter :layout="layout" /></template>
			<!-- The place of the fetch status with "Fetch now", the one action of the page. -->
			<template #fetch><FetchStatus :layout="layout" /></template>
			<!-- The place of the shortcut help. -->
			<template #help></template>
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
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import CustomerFilter from "./components/CustomerFilter.vue";
import EntryList from "./components/EntryList.vue";
import FetchStatus from "./components/FetchStatus.vue";
import MappingForm from "./components/MappingForm.vue";
import PeriodPicker from "./components/PeriodPicker.vue";
import StateTotals from "./components/StateTotals.vue";
import States from "./components/States.vue";
import { layout_class, layout_for, layout_traits, watch_width } from "./layout.js";
import DesktopLayout from "./layouts/DesktopLayout.vue";
import MobileLayout from "./layouts/MobileLayout.vue";
import TabletLayout from "./layouts/TabletLayout.vue";
import { motion_properties, watch_reduced_motion } from "./motion.js";
import { page_state } from "./states.js";
import { STORE_KEY } from "./store.js";

const props = defineProps({
	// The layout to start with, for a renderer that cannot measure; in the desk the width decides at once.
	initial_layout: { type: String, default: null },
});

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const layout = ref(props.initial_layout);
// Whether the person asked the system for reduced motion; the root then carries zero durations for every
// component (motion.js).
const reduced = ref(false);
let stop_watching = () => {};
let stop_watching_motion = () => {};

const ARRANGEMENTS = { mobile: MobileLayout, tablet: TabletLayout, desktop: DesktopLayout };
// Nothing is arranged before the width is measured, so a phone never flashes the wide grid.
const arrangement = computed(() => (layout_traits(layout.value) ? ARRANGEMENTS[layout.value] : null));
// Which regions the state of the page keeps, and whether it takes the place of the list (states.js).
const view = computed(() => page_state(state));

onMounted(() => {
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
});
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. */
/* The easing and the durations come from motion.js as custom properties set on this element. */
.stempelwerk-import {
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
	min-width: 0;
}

/* A visible focus ring (2 px in --primary, 2 px apart) on everything that can hold the focus, a heading focused
   by script included; the desk's own --focus-default shadow on its controls stays too. The root's class is
   doubled on purpose: the desk resets the outline of its native controls with rules that outweigh a single class
   with :focus-visible. */
.stempelwerk-import.stempelwerk-import :focus-visible {
	outline: 2px solid var(--primary);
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
