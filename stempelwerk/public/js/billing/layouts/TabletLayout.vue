<template>
	<div class="stempelwerk-billing__tablet">
		<div class="stempelwerk-billing__page-head">
			<section class="stempelwerk-billing__toolbar" :aria-label="__('Period and fetch')">
				<slot name="toolbar" />
			</section>
			<!-- The batch of all ready customers starts here; the dialog is a component of its own. -->
			<div data-component="BatchDialog" class="stempelwerk-billing__batch-place"><BatchDialog part="button" :layout="layout" /></div>
		</div>
		<!-- The states of the whole page (loading, empty, not set up, error) are a region of their own. -->
		<slot name="states" />
		<div v-if="ready" class="stempelwerk-billing__workspace">
			<nav class="stempelwerk-billing__column stempelwerk-billing__customers" :aria-label="__('Customers')">
				<slot name="customers" />
			</nav>
			<section
				class="stempelwerk-billing__column stempelwerk-billing__detail"
				:aria-label="selection_title(state.route) || __('Entries')"
			>
				<template v-if="state.route.customer">
					<h2 class="stempelwerk-billing__customer" tabindex="-1">{{ selection_title(state.route) }}</h2>
					<slot name="options" />
					<DetailTabs>
						<template #entries><slot name="entries" /></template>
						<template #preview><slot name="preview" /></template>
					</DetailTabs>
					<slot name="summary" />
				</template>
				<p v-else class="stempelwerk-billing__hint">{{ __("Choose a customer from the list.") }}</p>
			</section>
		</div>
	</div>
</template>

<script setup>
// From 768 to 1199 pixels: the customer list (264 pixels) beside the detail area, whose tabs "Entries | Preview"
// stand for the third column of the desktop, with the summary bar sticking to the bottom of the detail area
// (design.md, "Tablet (820)"). The tab order follows the design: head, toolbar, customers, options, tabs, entries,
// summary bar.
import { inject } from "vue";
import BatchDialog from "../components/BatchDialog.vue";
import { selection_title } from "../customer_list.js";
import { STORE_KEY } from "../store.js";
import DetailTabs from "./DetailTabs.vue";

defineProps({
	layout: { type: String, default: null },
	ready: { type: Boolean, default: false },
});

const state = inject(STORE_KEY).state;
</script>

<style>
.stempelwerk-billing__tablet {
	display: grid;
	gap: 12px;
	min-width: 0;
}

/* The summary bar sticks to the bottom of the window; whatever gets the focus keeps clear of it. */
.stempelwerk-billing__tablet :is(button, a, input, select, textarea, [tabindex]) {
	scroll-margin-bottom: 120px;
}

/* The head of the tablet and the desktop: the toolbar at the left, the batch place at the right end of the same row
   while there is room. The rows align at their top, so the hint under the batch button hangs below the row instead
   of pushing the toolbar down to its middle. */
.stempelwerk-billing__page-head {
	display: flex;
	flex-wrap: wrap;
	align-items: flex-start;
	gap: 8px 16px;
}

.stempelwerk-billing__page-head .stempelwerk-billing__toolbar {
	margin-bottom: 0;
}

.stempelwerk-billing__page-head .stempelwerk-billing__batch-place {
	margin-left: auto;
}

/* 820 (design.md, "Tablet (820)"): two rows, both from the left. The fetch line gives up width before it wraps
   whole, so period, fetch and the shortcuts share the first row and the batch buttons take the second; its text
   wraps within itself instead. */
.stempelwerk-billing__tablet .stempelwerk-billing__toolbar {
	flex: 1 1 100%;
	align-items: center;
}

.stempelwerk-billing__tablet .stempelwerk-billing__toolbar > .stempelwerk-billing__fetch {
	flex: 1 1 0;
	flex-wrap: nowrap;
	min-width: 240px;
}

.stempelwerk-billing__tablet .stempelwerk-billing__fetch-text {
	min-width: 0;
}

.stempelwerk-billing__tablet .stempelwerk-billing__batch-place {
	margin-left: 0;
}

.stempelwerk-billing__tablet .stempelwerk-billing__batch {
	justify-content: flex-start;
}

.stempelwerk-billing__tablet .stempelwerk-billing__batch-why {
	text-align: left;
}

.stempelwerk-billing__batch-place:empty {
	display: none;
}

.stempelwerk-billing__tablet .stempelwerk-billing__workspace {
	grid-template-columns: 264px minmax(0, 1fr);
	align-items: start;
}

.stempelwerk-billing__tablet .stempelwerk-billing__summary-bar {
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
}
</style>
