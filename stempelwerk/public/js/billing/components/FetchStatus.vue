<template>
	<div class="stempelwerk-billing__fetch">
		<span :id="line_id" :class="[layout === 'desktop' ? 'indicator-pill' : 'indicator', line.indicator, 'stempelwerk-billing__fetch-text']">{{ line.text }}</span>
		<a v-if="line.details" class="stempelwerk-billing__fetch-link" :href="FETCH_LOG_ROUTE">{{ __("Details") }}</a>
		<button v-if="line.retry" type="button" class="btn btn-default btn-xs" :disabled="state.fetching" @click="store.fetch_now()">{{ __("Retry") }}</button>
		<button
			type="button"
			class="btn btn-default btn-sm stempelwerk-billing__fetch-now"
			:disabled="state.fetching"
			:aria-busy="state.fetching ? 'true' : 'false'"
			:aria-describedby="line_id"
			@click="store.fetch_now()"
		>
			<!-- Idle, an arrow into a tray ("fetch"); only while a fetch runs the turning ring, so the idle button never
			     looks busy (design.md, Mobile: "Während des Laufs dreht sich das Symbol"). -->
			<span v-if="state.fetching" class="stempelwerk-billing__fetch-icon stempelwerk-billing__spinner" aria-hidden="true"></span>
			<svg
				v-else
				class="stempelwerk-billing__fetch-glyph"
				viewBox="0 0 16 16"
				width="16"
				height="16"
				fill="none"
				stroke="currentColor"
				stroke-width="1.5"
				stroke-linecap="round"
				stroke-linejoin="round"
				aria-hidden="true"
				focusable="false"
			><path d="M8 2.5v7.5M4.75 6.75 8 10l3.25-3.25M3 13.5h10" /></svg>
			<span class="stempelwerk-billing__fetch-label">{{ __("Fetch now") }}</span>
		</button>
	</div>
</template>

<script setup>
// The status of the fetch from Kimai and the button that starts one. The line comes from fetch_status.js; the
// colour of its indicator always stands beside its text. The result of a run arrives through the store's
// realtime handler and is announced in the page's one live region, so this component holds no region of its own.
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import { FETCH_LOG_ROUTE, fetch_line } from "../fetch_status.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const line_id = "stempelwerk-billing-fetch-line";
// Ticks once a minute, so "12 minutes ago" moves on while the page stays open.
const minute = ref(0);
let timer = null;

// The desk's prettyDate (frappe/public/js/frappe/utils/pretty_date.js) reads the server's wall-clock time in
// the site's zone and says it in the user's language; outside the desk the time is shown as it came.
function relative(time) {
	return typeof globalThis.prettyDate === "function" ? globalThis.prettyDate(time) : time;
}

const line = computed(() => {
	minute.value;
	return fetch_line(
		{ fetch: state.fetch, fetching: state.fetching, fetch_error: state.fetch_error },
		relative
	);
});

onMounted(() => {
	timer = setInterval(() => (minute.value += 1), 60000);
});

onBeforeUnmount(() => clearInterval(timer));
</script>

<style>
.stempelwerk-billing__fetch {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	min-width: 0;
	font-size: var(--text-sm);
}

.stempelwerk-billing__fetch-text {
	white-space: normal;
	color: var(--text-color);
}

.stempelwerk-billing__fetch-glyph {
	flex-shrink: 0;
}

/* Mobile (design.md, "Abrufzeile"): one line of dot and text with the 44 px icon button at its right end, "Details"
   right after the text; no gaps of a wrapping flex row. */
.stempelwerk-billing--mobile .stempelwerk-billing__fetch {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto auto auto;
	gap: 0 4px;
}

.stempelwerk-billing--mobile .stempelwerk-billing__fetch-now {
	margin-left: 0;
}

.stempelwerk-billing__fetch-link {
	color: var(--text-color);
	text-decoration: underline;
}

.stempelwerk-billing__fetch-now {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	margin-left: auto;
}

/* A circular arrow drawn with the text colour, so it follows the theme without an icon of its own. */
.stempelwerk-billing__fetch-icon {
	width: 12px;
	height: 12px;
	border: 2px solid var(--text-muted);
	border-top-color: transparent;
	border-radius: 50%;
}

.stempelwerk-billing__spinner {
	border-color: var(--text-color);
	border-top-color: transparent;
	animation: stempelwerk-billing-spin 800ms linear infinite;
}

/* Below 768 pixels the button is the icon alone; its text stays for screen readers. */
.stempelwerk-billing--mobile .stempelwerk-billing__fetch-now {
	min-width: 44px;
	justify-content: center;
}

.stempelwerk-billing--mobile .stempelwerk-billing__fetch-label {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}

@keyframes stempelwerk-billing-spin {
	to {
		transform: rotate(360deg);
	}
}

/* The spinner stops when motion is reduced; the text "Fetching from Kimai…" still says what happens. */
@media (prefers-reduced-motion: reduce) {
	.stempelwerk-billing__spinner {
		animation: none;
	}
}
</style>
