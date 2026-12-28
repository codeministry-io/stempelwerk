<template>
	<div class="stempelwerk-import__tablet">
		<section v-if="keeps.length" class="stempelwerk-import__toolbar" data-region="toolbar" :aria-label="__('Period, customer and fetch')">
			<slot v-if="keeps.includes('period')" name="period" />
			<slot v-if="keeps.includes('company')" name="company" />
			<slot v-if="keeps.includes('filter')" name="filter" />
			<button v-if="filtered && keeps.includes('filter')" type="button" class="btn btn-default btn-sm" @click="store.reset_filters()">{{ __("Reset filters") }}</button>
			<div class="stempelwerk-import__toolbar-fetch">
				<slot v-if="keeps.includes('fetch')" name="fetch" />
			</div>
			<slot name="help" />
		</section>
		<slot v-if="keeps.includes('totals')" name="totals" />
		<slot name="states" />
		<slot v-if="ready" name="entries" />
	</div>
</template>

<script setup>
// From 768 to 1199 pixels: one column in full width, the entries visible at once. From the top: the toolbar with
// the period, the choice of the company, the customer filter and, while a filter is set, the button that lifts them, then the fetch and the
// shortcut help at the right, in a second row where the first has no room for them; the totals per state, three
// in a row; the states of the page; the list as a grid. Nothing sticks, and every control is a 44 pixel target
// (Import.vue).
import { computed, inject } from "vue";
import { has_filters } from "../route.js";
import { STORE_KEY } from "../store.js";

defineProps({
	layout: { type: String, default: null },
	ready: { type: Boolean, default: false },
	keeps: { type: Array, default: () => [] },
});

const store = inject(STORE_KEY);
const filtered = computed(() => has_filters(store.state.route));
</script>

<style>
.stempelwerk-import__tablet {
	display: grid;
	gap: var(--margin-md);
	min-width: 0;
}

/* The fetch takes the room between the filters and the help, from 240 pixels (460 below 1200 pixels, see below). */
.stempelwerk-import__toolbar-fetch {
	display: flex;
	flex: 1 1 240px;
	align-items: center;
	justify-content: flex-end;
	gap: 8px;
	min-width: 0;
}

/* The fetch asks for 460 pixels: its action, the way to the log and the 270 pixels its status needs for two lines.
   Where the period and the filters leave less, it goes to a second row and takes the help with it. */
.stempelwerk-import__tablet .stempelwerk-import__toolbar {
	flex-wrap: wrap;
	min-height: 44px;
}

.stempelwerk-import__tablet .stempelwerk-import__toolbar-fetch {
	flex-basis: 460px;
	min-width: min-content;
}

.stempelwerk-import__tablet .stempelwerk-import__fetch-status {
	min-width: 240px;
}
</style>
