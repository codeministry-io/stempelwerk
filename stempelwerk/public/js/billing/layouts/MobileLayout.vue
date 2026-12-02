<template>
	<div ref="root" class="stempelwerk-billing__mobile" :data-level="level">
		<template v-if="level === 'customers' || !ready">
			<section class="stempelwerk-billing__toolbar stempelwerk-billing__toolbar--sticky" :aria-label="__('Period and fetch')">
				<slot name="toolbar" />
			</section>
			<!-- The states of the whole page (loading, empty, not set up, error) are a region of their own. -->
			<slot name="states" />
			<template v-if="ready">
				<nav
					class="stempelwerk-billing__level"
					:class="motion_class"
					:aria-label="__('Customers')"
				>
					<slot name="customers" />
				</nav>
				<div class="stempelwerk-billing__action-bar">
					<!-- The batch of all ready customers starts here; the dialog is a component of its own. -->
					<div data-component="BatchDialog"><BatchDialog part="button" :layout="layout" /></div>
				</div>
			</template>
		</template>

		<section v-else class="stempelwerk-billing__level" :class="motion_class" :aria-labelledby="heading_id">
			<div class="stempelwerk-billing__level-head">
				<button
					type="button"
					class="btn btn-default btn-sm stempelwerk-billing__back"
					:aria-label="__('Back to the customers')"
					@click="store.select_customer(null)"
				>
					<span aria-hidden="true">‹</span> {{ __("Customers") }}
				</button>
				<h2 :id="heading_id" ref="heading" class="stempelwerk-billing__customer" tabindex="-1">{{ selection_title(state.route) }}</h2>
			</div>
			<!-- A failure after data was shown is said here too; the customer's work stays below it. -->
			<slot name="states" />
			<DetailTabs>
				<template #options><slot name="options" /></template>
				<template #entries><slot name="entries" /></template>
				<template #preview><slot name="preview" /></template>
			</DetailTabs>
			<slot name="summary" />
		</section>
	</div>
</template>

<script setup>
// Below 768 pixels: two levels with push navigation instead of columns (design.md, "Mobile (390)"). The level is
// read from the route (levels.js): a selected customer is the second level and "back" clears it, so the browser's
// back button and the desk's back gesture work through the URL without logic of their own. After a move the focus
// goes to the customer's heading, or back to the customer's row in the list.
import { computed, inject, nextTick, ref, watch } from "vue";
import { level_focus, level_motion, mobile_level } from "../levels.js";
import BatchDialog from "../components/BatchDialog.vue";
import { selection_title } from "../customer_list.js";
import { STORE_KEY } from "../store.js";
import DetailTabs from "./DetailTabs.vue";

defineProps({
	layout: { type: String, default: null },
	ready: { type: Boolean, default: false },
});

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const heading = ref(null);
const motion = ref(null);
const heading_id = "stempelwerk-billing-level-heading";

const level = computed(() => mobile_level(state.route));
const motion_class = computed(() => (motion.value ? `stempelwerk-billing__level--${motion.value}` : ""));

function row_of(key) {
	const escape = globalThis.CSS && CSS.escape ? CSS.escape : (text) => text.replace(/["\\]/g, "\\$&");
	return root.value && root.value.querySelector(`[role="option"][data-key="${escape(key)}"]`);
}

watch(
	() => state.route,
	async (after, before) => {
		if (!before) return;
		motion.value = level_motion(before, after);
		const focus = level_focus(before, after);
		if (!focus) return;
		await nextTick();
		const target = focus.target === "heading" ? heading.value : row_of(focus.key);
		if (target) target.focus();
	}
);
</script>

<style>
.stempelwerk-billing__mobile {
	display: grid;
	gap: 12px;
	min-width: 0;
	overflow-wrap: anywhere;
}

/* The bars stick to the edges of the window; whatever gets the focus keeps clear of them. */
.stempelwerk-billing__mobile :is(button, a, input, select, textarea, [tabindex]) {
	scroll-margin-top: 72px;
	scroll-margin-bottom: 96px;
}

.stempelwerk-billing__toolbar--sticky {
	position: sticky;
	top: 0;
	z-index: 2;
	padding: 8px 0;
	margin-bottom: 0;
	background: var(--fg-color);
}

/* Two tight rows instead of a loose wrap: the period with the shortcut help at its right, then the fetch line
   across the width (design.md, Mobile "Ebene 1"). */
.stempelwerk-billing__mobile .stempelwerk-billing__toolbar {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto;
	align-items: center;
	gap: 4px 8px;
}

.stempelwerk-billing__mobile .stempelwerk-billing__toolbar > .stempelwerk-billing__fetch {
	grid-column: 1 / -1;
	order: 1;
}

.stempelwerk-billing__level {
	display: grid;
	align-content: start;
	gap: 12px;
	min-width: 0;
}

.stempelwerk-billing__level--forward {
	animation: stempelwerk-billing-level-forward var(--stempelwerk-billing-duration-long) var(--stempelwerk-billing-ease);
}

.stempelwerk-billing__level--back {
	animation: stempelwerk-billing-level-back var(--stempelwerk-billing-duration-long) var(--stempelwerk-billing-ease);
}

.stempelwerk-billing__level-head {
	display: grid;
	justify-items: start;
	gap: 8px;
}

.stempelwerk-billing__back {
	min-width: 44px;
}

.stempelwerk-billing__action-bar {
	position: sticky;
	bottom: 0;
	z-index: 1;
	padding: 12px 0 calc(12px + env(safe-area-inset-bottom));
	background: var(--fg-color);
	border-top: 1px solid var(--border-color);
}

/* Until the batch dialog fills its place, the bar holds nothing and takes no room. */
.stempelwerk-billing__action-bar:has(> [data-component="BatchDialog"]:empty) {
	display: none;
}

@keyframes stempelwerk-billing-level-forward {
	from {
		opacity: 0;
		transform: translateX(24px);
	}
}

@keyframes stempelwerk-billing-level-back {
	from {
		opacity: 0;
		transform: translateX(-24px);
	}
}

@media (prefers-reduced-motion: reduce) {
	.stempelwerk-billing__level--forward,
	.stempelwerk-billing__level--back {
		animation: none;
	}
}
</style>
