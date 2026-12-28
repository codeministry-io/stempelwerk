<template>
	<div ref="root" class="stempelwerk-import__fetch" :data-state="line.state">
		<p :id="line_id" class="stempelwerk-import__fetch-status" :title="line.text">
			<span v-if="layout === 'desktop'" :class="['indicator-pill', line.indicator, 'stempelwerk-import__fetch-text']"><span class="stempelwerk-import__fetch-words">{{ line.text }}</span></span>
			<span v-else :class="['indicator', line.indicator, 'stempelwerk-import__fetch-text']">{{ layout === "mobile" ? line.headline : line.text }}</span>
			<span v-if="layout === 'mobile' && line.counts.length" class="stempelwerk-import__fetch-counts">{{ line.counts.join(" · ") }}</span>
		</p>
		<a v-if="line.details" class="stempelwerk-import__fetch-link" :href="line.details">{{ __("Details") }}</a>
		<!-- Several connections: "Details" shows a row for each, in a bottom sheet or a popover. -->
		<template v-if="line.several">
			<button
				ref="trigger"
				type="button"
				class="btn btn-default btn-sm stempelwerk-import__fetch-details"
				aria-haspopup="dialog"
				:aria-expanded="open ? 'true' : 'false'"
				:aria-controls="panel_id"
				data-action="details"
				@click="open ? close(true) : show()"
			>{{ __("Details") }}</button>
			<div v-if="sheet" v-show="open" class="stempelwerk-connections__backdrop" aria-hidden="true" @click="close(true)"></div>
			<div
				:id="panel_id"
				ref="panel"
				role="dialog"
				tabindex="-1"
				:aria-modal="sheet ? 'true' : undefined"
				:aria-label="__('State of the connections')"
				:class="sheet ? 'stempelwerk-connections__sheet' : 'stempelwerk-connections__popover'"
				v-show="open"
				@keydown="on_panel_key"
			>
				<div v-if="sheet" class="stempelwerk-connections__grip" aria-hidden="true"></div>
				<ConnectionRows :store="store" :layout="layout" />
				<a v-if="state.can_read_fetch_log" class="stempelwerk-import__fetch-link" :href="FETCH_LOG_ROUTE">{{ __("Fetch log") }}</a>
			</div>
		</template>
		<button v-if="line.retry" type="button" class="btn btn-default btn-sm stempelwerk-import__fetch-retry" :data-retry="line.reread ? 'read' : 'fetch'" @click="line.reread ? store.read_fetch() : store.fetch_now()">{{ __("Retry") }}</button>
		<button
			type="button"
			:class="['btn', 'btn-primary', layout === 'desktop' ? 'btn-sm' : null, 'stempelwerk-import__fetch-now']"
			:disabled="state.fetching || line.state === 'none' || undefined"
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
// With several connections in view the line stands for all of them and "Details" opens their rows (ConnectionRows.vue).
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { FETCH_LOG_ROUTE, selection_line } from "../fetch_status.js";
import { relative_time } from "../format.js";
import { STORE_KEY } from "../store.js";
import ConnectionRows from "./ConnectionRows.vue";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const line_id = "stempelwerk-import-fetch-line";
// Ticks once a minute, so "12 minutes ago" moves on while the page stays open.
const minute = ref(0);
let timer = null;

const line = computed(() => {
	minute.value;
	return selection_line(state, relative_time);
});

const panel_id = "stempelwerk-import-connections";
const root = ref(null);
const trigger = ref(null);
const panel = ref(null);
const open = ref(false);
const sheet = computed(() => props.layout === "mobile");

async function show() {
	open.value = true;
	await nextTick();
	if (panel.value) panel.value.focus();
}

// Closes the panel; the focus goes back to its button unless the person clicked elsewhere.
function close(return_focus) {
	if (!open.value) return;
	open.value = false;
	if (return_focus && trigger.value) trigger.value.focus();
}

// Esc closes; in the modal sheet Tab stays inside.
function on_panel_key(event) {
	if (event.key === "Escape") {
		event.stopPropagation();
		close(true);
		return;
	}
	if (event.key !== "Tab" || !sheet.value) return;
	event.preventDefault();
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next !== null) items[next].focus();
}

// A click outside the popover closes it, as the desk's own popovers do.
function on_pointer(event) {
	if (open.value && root.value && !root.value.contains(event.target)) close(false);
}

watch([sheet, () => line.value.several], () => close(false));

onMounted(() => {
	timer = setInterval(() => (minute.value += 1), 60000);
	document.addEventListener("pointerdown", on_pointer);
});
onBeforeUnmount(() => {
	clearInterval(timer);
	document.removeEventListener("pointerdown", on_pointer);
});
</script>

<style>
.stempelwerk-import__fetch {
	position: relative;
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

.stempelwerk-import__fetch-details {
	flex: 0 0 auto;
}

/* The rows of the connections: a popover below the status, a bottom sheet below 768 pixels. */
.stempelwerk-connections__popover,
.stempelwerk-connections__sheet {
	z-index: 1030;
	overflow-y: auto;
	padding: 12px 16px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	color: var(--text-color);
}

.stempelwerk-connections__popover {
	position: absolute;
	top: calc(100% + 4px);
	right: 0;
	width: 440px;
	max-width: 100vw;
	max-height: 480px;
	border-radius: var(--border-radius-lg);
	box-shadow: var(--shadow-md);
}

.stempelwerk-connections__sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	max-height: 80vh;
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
	border-radius: var(--border-radius-lg) var(--border-radius-lg) 0 0;
	animation: stempelwerk-import-sheet var(--stempelwerk-import-duration-long) var(--stempelwerk-import-ease);
}

.stempelwerk-connections__grip {
	width: 36px;
	height: 4px;
	margin: 0 auto 8px;
	border-radius: 2px;
	background: var(--border-color);
}

.stempelwerk-connections__backdrop {
	position: fixed;
	inset: 0;
	z-index: 1029;
	background: var(--text-color);
	opacity: 0.32;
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
