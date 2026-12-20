<template>
	<div class="stempelwerk-import__mobile" :style="{ '--stempelwerk-import-sticky': `${sticky}px` }">
		<section
			v-if="keeps.includes('period')"
			ref="toolbar"
			class="stempelwerk-import__toolbar stempelwerk-import__toolbar--sticky"
			data-region="toolbar"
			:aria-label="__('Period, customer and fetch')"
		>
			<slot name="period" />
			<slot v-if="keeps.includes('filter')" name="filter" />
		</section>
		<!-- The line of the fetch scrolls with the page. The shortcut help shows nothing here: below 768 pixels it
		     is an item in the menu of the page's head. -->
		<div v-if="keeps.includes('fetch')" class="stempelwerk-import__fetch-line">
			<slot name="fetch" />
			<slot name="help" />
		</div>
		<slot v-if="keeps.includes('totals')" name="totals" />
		<slot name="states" />
		<slot v-if="ready" name="entries" />
	</div>
</template>

<script setup>
// Below 768 pixels: one level, one column. From the top: the toolbar with the period and the customer filter,
// which sticks; the line of the fetch; the totals per state in two rows; the states of the page; the list under
// its days. Nothing sticks to the bottom. The head of a day sticks below the toolbar, whose measured height the
// list reads as --stempelwerk-import-sticky.
import { onBeforeUnmount, onMounted, ref } from "vue";
import { watch_height } from "../layout.js";

defineProps({
	layout: { type: String, default: null },
	// Whether the list is shown: false while a state of the page takes its place.
	ready: { type: Boolean, default: false },
	// The regions that stay in the state shown (states.js): "period", "filter", "fetch", "totals".
	keeps: { type: Array, default: () => [] },
});

const toolbar = ref(null);
const sticky = ref(52);
let stop = () => {};

onMounted(() => {
	if (toolbar.value) stop = watch_height(toolbar.value, (height) => (sticky.value = Math.round(height)));
});
onBeforeUnmount(() => stop());
</script>

<style>
.stempelwerk-import__mobile {
	display: grid;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-import__toolbar {
	display: flex;
	align-items: center;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-import__toolbar--sticky {
	position: sticky;
	top: var(--stempelwerk-import-head, 0px);
	z-index: 3;
	flex-wrap: wrap;
	justify-content: space-between;
	row-gap: 4px;
	min-height: 52px;
	/* Over the margin of the page to its edge, so nothing scrolls past beside the toolbar while it sticks. */
	margin-inline: calc(-1 * var(--padding-md));
	padding: 4px var(--padding-md);
	background: var(--fg-color);
}

.stempelwerk-import__fetch-line {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-import__fetch-line:empty {
	display: none;
}
</style>
