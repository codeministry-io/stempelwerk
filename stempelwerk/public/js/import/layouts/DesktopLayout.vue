<template>
	<div class="stempelwerk-import__desktop">
		<section v-if="keeps.length" class="stempelwerk-import__toolbar" data-region="toolbar" :aria-label="__('Period, customer and fetch')">
			<slot v-if="keeps.includes('period')" name="period" />
			<slot v-if="keeps.includes('company')" name="company" />
			<slot v-if="keeps.includes('filter')" name="filter" />
			<div class="stempelwerk-import__toolbar-fetch">
				<slot v-if="keeps.includes('fetch')" name="fetch" />
			</div>
			<slot name="help" />
		</section>
		<slot v-if="keeps.includes('totals')" name="totals" />
		<slot name="states" />
		<div v-if="ready" ref="place" class="stempelwerk-import__card-place" :style="{ '--stempelwerk-import-card': `${height}px` }">
			<slot name="entries" />
		</div>
	</div>
</template>

<script setup>
// From 1200 pixels: one working list in full width. From the top: the toolbar with the period, the choice of
// the company and the customer filter at the left and the fetch and the shortcut help at the right; the totals per state; the states of the
// page; the card of the list, which reaches to 30 pixels above the bottom of the window, is at least 560 pixels
// high and scrolls for itself, so the page does not scroll (layout.js, card_height).
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { CARD, card_height } from "../layout.js";

const props = defineProps({
	layout: { type: String, default: null },
	ready: { type: Boolean, default: false },
	keeps: { type: Array, default: () => [] },
});

const place = ref(null);
const height = ref(CARD.least);

// The card's place depends on what stands above it, so it is measured again whenever that may have changed.
function measure() {
	if (place.value) height.value = card_height(window.innerHeight, place.value.getBoundingClientRect().top + window.scrollY);
}

watch(
	() => [props.ready, props.keeps.join()],
	() => nextTick(measure)
);

onMounted(() => {
	measure();
	window.addEventListener("resize", measure);
});
onBeforeUnmount(() => window.removeEventListener("resize", measure));
</script>

<style>
.stempelwerk-import__desktop {
	display: grid;
	gap: var(--margin-md);
	min-width: 0;
}

.stempelwerk-import__desktop .stempelwerk-import__toolbar {
	min-height: 40px;
}

.stempelwerk-import__card-place {
	min-width: 0;
}

.stempelwerk-import__card-place > .stempelwerk-import__list {
	height: var(--stempelwerk-import-card);
}
</style>
