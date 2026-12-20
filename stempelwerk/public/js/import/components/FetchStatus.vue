<template>
	<div class="stempelwerk-import__fetch" :data-state="line.state">
		<p :id="line_id" class="stempelwerk-import__fetch-status" :title="line.text">
			<span v-if="layout === 'desktop'" :class="['indicator-pill', line.indicator, 'stempelwerk-import__fetch-text']"><span class="stempelwerk-import__fetch-words">{{ line.text }}</span></span>
			<span v-else :class="['indicator', line.indicator, 'stempelwerk-import__fetch-text']">{{ layout === "mobile" ? line.headline : line.text }}</span>
			<span v-if="layout === 'mobile' && line.counts.length" class="stempelwerk-import__fetch-counts">{{ line.counts.join(" · ") }}</span>
		</p>
		<a v-if="line.details" class="stempelwerk-import__fetch-link" :href="line.details">{{ __("Details") }}</a>
		<button v-if="line.retry" type="button" class="btn btn-default btn-sm stempelwerk-import__fetch-retry" :data-retry="line.reread ? 'read' : 'fetch'" @click="line.reread ? store.read_fetch() : store.fetch_now()">{{ __("Retry") }}</button>
		<button
			type="button"
			:class="['btn', 'btn-primary', layout === 'desktop' ? 'btn-sm' : null, 'stempelwerk-import__fetch-now']"
			:disabled="state.fetching || undefined"
			:aria-busy="state.fetching ? 'true' : 'false'"
			:aria-describedby="line_id"
			:title="layout === 'mobile' ? __('Fetch now') : undefined"
			data-shortcut="fetch-now"
			@click="store.fetch_now()"
		>
			<span v-if="state.fetching" class="stempelwerk-import__fetch-spinner" aria-hidden="true"></span>
			<svg v-else viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
				<path d="M8 2.5v7.5M4.75 6.75 8 10l3.25-3.25M3 13.5h10" />
			</svg>
			<span class="stempelwerk-import__fetch-label" :class="{ 'stempelwerk-import__fetch-label--hidden': layout === 'mobile' }">{{ __("Fetch now") }}</span>
		</button>
	</div>
</template>

<script setup>
// The state of the fetch from Kimai and "Fetch now", the one action of the page, which stands beside its status
// in every width: a line with a 44 pixel symbol below 768 pixels, a line in the middle of the toolbar with a
// primary button from there, a pill from 1200. The line comes from fetch_status.js; its colour always stands
// beside its text. "Retry" fetches again after a fetch that failed and
// only reads the state again when it was the state that could not be read. "Details" leads to the log of the fetches and shows only for a user who can read it. While a fetch is under way, asked for here, running or queued, the button is busy. The result
// arrives through the store's realtime handler and is announced in the page's one live region, so this component
// holds no region of its own and shows no toast.
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import { fetch_line } from "../fetch_status.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const line_id = "stempelwerk-import-fetch-line";
// Ticks once a minute, so "12 minutes ago" moves on while the page stays open.
const minute = ref(0);
let timer = null;

// The desk's prettyDate (frappe/public/js/frappe/utils/pretty_date.js at v16.61.0) reads the server's wall-clock
// time in the site's zone and says it in the user's language; outside the desk the time is shown as it came.
function relative(time) {
	return typeof globalThis.prettyDate === "function" ? globalThis.prettyDate(time) : time;
}

// Whether the counters of the export mark are shown: as the state of the fetch says, before it is read as the
// overview says, and before either as if it were on.
const export_mark = computed(() => {
	if (state.fetch_mark !== null) return state.fetch_mark;
	return !state.overview || Boolean(state.overview.export_mark);
});

const line = computed(() => {
	minute.value;
	return fetch_line(
		{
			fetch: state.fetch,
			fetching: state.fetching,
			fetch_error: state.fetch_error,
			fetch_read_error: state.fetch_read_error,
			export_mark: export_mark.value,
			can_read_fetch_log: state.can_read_fetch_log,
		},
		relative
	);
});

onMounted(() => {
	timer = setInterval(() => (minute.value += 1), 60000);
});
onBeforeUnmount(() => clearInterval(timer));
</script>

<style>
.stempelwerk-import__fetch {
	display: flex;
	align-items: center;
	gap: 8px;
	min-width: 0;
	flex: 1 1 auto;
}

/* At most two lines of status; what does not fit is in the log behind "Details". */
.stempelwerk-import__fetch-status {
	flex: 1 1 auto;
	min-width: 0;
	margin: 0;
	font-size: var(--text-sm);
	line-height: 1.4;
	display: -webkit-box;
	-webkit-box-orient: vertical;
	-webkit-line-clamp: 2;
	overflow: hidden;
}

.stempelwerk-import__fetch-text {
	white-space: normal;
	color: var(--text-color);
}

/* The way to the log stands beside the status, a target of its own: 44 pixels high below 1200. */
.stempelwerk-import__fetch-link {
	flex: 0 0 auto;
	display: inline-flex;
	align-items: center;
	color: var(--text-color);
	font-size: var(--text-sm);
	text-decoration: underline;
	white-space: nowrap;
}

.stempelwerk-import--mobile .stempelwerk-import__fetch-link,
.stempelwerk-import--tablet .stempelwerk-import__fetch-link {
	min-height: 44px;
}

/* Below 768 pixels the counts are the second line and stay one line; what does not fit is behind "Details". A
   head of two lines, the sentence of a failure, has no counts below it. */
.stempelwerk-import__fetch-counts {
	display: block;
	padding-left: 16px;
	overflow: hidden;
	color: var(--text-muted);
	text-overflow: ellipsis;
	white-space: nowrap;
}

.stempelwerk-import__fetch-now {
	flex: 0 0 auto;
	display: inline-flex;
	align-items: center;
	gap: 6px;
}

.stempelwerk-import__fetch-retry {
	flex: 0 0 auto;
}

/* From 768 pixels the status keeps to the right of its place, next to its action. */
.stempelwerk-import--tablet .stempelwerk-import__fetch-status,
.stempelwerk-import--desktop .stempelwerk-import__fetch-status {
	text-align: right;
}

/* From 1200 pixels the pill is one line as wide as its words; where the toolbar has less room they end in an ellipsis,
   the dot stays, and the title says them whole. */
.stempelwerk-import--desktop .stempelwerk-import__fetch-status {
	display: flex;
	justify-content: flex-end;
}

.stempelwerk-import--desktop .stempelwerk-import__fetch-text {
	min-width: 0;
	max-width: 100%;
}

.stempelwerk-import__fetch-words {
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

/* Below 1200 pixels the status is running text of at most two lines. The desk's .indicator is a flex box
   (common/indicator.scss at v16.61.0), which would neither wrap as text nor be clamped and would squeeze its dot;
   here it is inline, and its dot an inline block before the first word. What does not fit is behind "Details"
   and in the title of the line. */
.stempelwerk-import--mobile .stempelwerk-import__fetch-text,
.stempelwerk-import--tablet .stempelwerk-import__fetch-text {
	display: inline;
}

.stempelwerk-import--mobile .stempelwerk-import__fetch-text::before,
.stempelwerk-import--tablet .stempelwerk-import__fetch-text::before {
	display: inline-block;
	vertical-align: 1px;
}

/* A dot never gives way to the text beside it. */
.stempelwerk-import__fetch-text::before {
	flex: none;
}

/* Below 768 pixels the button is the symbol alone; its text stays for a screen reader. */
.stempelwerk-import__fetch-label--hidden {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}

.stempelwerk-import__fetch-spinner {
	width: 12px;
	height: 12px;
	border: 2px solid currentColor;
	border-top-color: transparent;
	border-radius: 50%;
	animation: stempelwerk-import-spin 800ms linear infinite;
}

@keyframes stempelwerk-import-spin {
	to {
		transform: rotate(360deg);
	}
}

/* The ring stands still when motion is reduced; the text "Fetching from Kimai…" still says what happens. */
@media (prefers-reduced-motion: reduce) {
	.stempelwerk-import__fetch-spinner {
		animation: none;
	}
}
</style>
