<template>
	<div class="stempelwerk-import" :aria-busy="state.loading ? 'true' : 'false'">
		<!-- One polite live region for the whole page: the fetch, the list and the mapping announce through it. -->
		<p class="stempelwerk-import__announcer" role="status" aria-live="polite" aria-atomic="true">
			{{ state.announcement }}
		</p>
	</div>
</template>

<script setup>
// The shell of the import overview: its live region and, around it, the regions every layout gets.
import { inject } from "vue";
import { STORE_KEY } from "./store.js";

const store = inject(STORE_KEY);
const state = store.state;
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. */
.stempelwerk-import {
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
	min-width: 0;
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
