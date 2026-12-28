<template>
	<section
		ref="root"
		class="stempelwerk-import__list"
		data-region="list"
		@focusin="on_focus"
		:aria-label="__('Imported entries')"
		:aria-busy="state.list_loading ? 'true' : 'false'"
		:style="layout === 'mobile' ? undefined : { '--stempelwerk-import-columns': grid_template(shown_columns), '--stempelwerk-import-total': duration_at }"
	>
		<header class="stempelwerk-import__list-head">
			<p class="stempelwerk-import__list-summary">
				{{ summary }} <span v-if="footer" class="stempelwerk-import__list-order">{{ __("latest first") }}</span>
			</p>
			<!-- From 768 to 1200 pixels the toolbar lifts the filters (layouts/TabletLayout.vue). -->
			<button v-if="filtered && layout !== 'tablet'" type="button" class="btn btn-default btn-xs" @click="store.reset_filters()">{{ __("Reset filters") }}</button>
		</header>

		<div v-if="notice" class="stempelwerk-import__list-notice">
			<span class="indicator orange" aria-hidden="true"></span>
			<span class="stempelwerk-import__list-notice-text">{{ notice.text }}</span>
			<template v-if="layout === 'desktop'">
				<button v-if="has_unmapped" type="button" class="btn btn-default btn-xs" @click="focus_first_unmapped">{{ __("Go to the first") }}</button>
				<button type="button" class="btn btn-default btn-xs" @click="store.set_state('unmapped')">{{ __("Show only these") }}</button>
			</template>
			<button v-else type="button" class="btn btn-default btn-sm stempelwerk-import__notice-show" @click="store.set_state('unmapped')">{{ __("Show") }}</button>
		</div>
		<p v-if="note" class="stempelwerk-import__list-note">{{ note }}</p>
		<p v-if="state.list_error" class="stempelwerk-import__list-error" role="alert">{{ state.list_error }}</p>

		<!-- Before the first page: rows in the height of real ones, shown only after 300 ms. -->
		<div v-if="!state.list" class="stempelwerk-import__skeleton" role="status" :aria-label="__('Loading the entries…')">
			<div v-for="index in 6" :key="index" class="stempelwerk-import__skeleton-row" aria-hidden="true"></div>
		</div>

		<div v-else-if="!state.list.entries.length" class="stempelwerk-import__list-empty" :class="{ 'stempelwerk-import__list-empty--positive': empty.positive }">
			<p>{{ empty.text }}</p>
			<button v-if="empty.reset" type="button" class="btn btn-default btn-sm" @click="store.reset_filters()">{{ __("Reset filters") }}</button>
		</div>

		<!-- Below 768 pixels: the entries under their days, latest first; the head of a day sticks below the toolbar. -->
		<template v-else-if="layout === 'mobile'">
			<section v-for="group in groups" :key="group.date" class="stempelwerk-import__day" :aria-labelledby="`stempelwerk-import-day-${group.date}`">
				<h3 :id="`stempelwerk-import-day-${group.date}`" class="stempelwerk-import__day-head">
					<span>{{ group.label }}</span>
					<span>{{ group.total }}</span>
				</h3>
				<ul class="stempelwerk-import__day-entries">
					<EntryRow v-for="row in group.rows" :key="row.key" :row="row" layout="mobile" :export_mark="export_mark" :fresh="state.fresh.includes(row.key)" :tabstop="row.key === tabstop" @map="store.open_mapping" />
				</ul>
			</section>
			<!-- The mapping form is a bottom sheet here; it stands once, outside the days. -->
			<slot v-if="open_entry" name="mapping" :entry="open_entry" :kind="state.form.kind" />
		</template>

		<!-- From 768 pixels: one grid. Its rows are in the order of the server; there is no sorting. -->
		<div
			v-else
			role="grid"
			class="stempelwerk-import__grid"
			:aria-label="__('Imported entries')"
			:aria-rowcount="state.list.total + 1"
		>
			<div role="row" class="stempelwerk-import__row stempelwerk-import__columns">
				<span
					v-for="column in shown_columns"
					:key="column.key"
					role="columnheader"
					class="stempelwerk-import__cell"
					:class="{ 'stempelwerk-import__cell--numeric': column.numeric }"
				>{{ column.label }}</span>
			</div>
			<template v-for="row in rows" :key="row.key">
				<EntryRow :row="row" :layout="layout" :export_mark="export_mark" :fresh="state.fresh.includes(row.key)" :tabstop="row.key === tabstop" @map="store.open_mapping" />
				<!-- The mapping form unfolds as a row of its own below the entry it maps. -->
				<div v-if="$slots.mapping && open_entry && open_entry.timesheet === row.key" role="row" class="stempelwerk-import__form-row">
					<div role="gridcell" :aria-colspan="shown_columns.length">
						<slot name="mapping" :entry="open_entry" :kind="state.form.kind" />
					</div>
				</div>
			</template>
		</div>

		<footer v-if="footer" class="stempelwerk-import__list-foot">
			<p v-if="footer.total" class="stempelwerk-import__total" :class="{ 'stempelwerk-import__row': layout !== 'mobile' }">
				<span>{{ footer.total.label }}</span>
				<span class="stempelwerk-import__total-hours">{{ layout === "mobile" ? footer.total.hours : footer.total.clock }}</span>
			</p>
			<div class="stempelwerk-import__list-more">
				<span>{{ footer.shown }}</span>
				<button v-if="state.list.more" type="button" class="btn btn-default btn-sm" :disabled="state.loading_more || state.list_loading || undefined" @click="store.load_more()">{{ more_label(state.list, options.numbers) }}</button>
			</div>
		</footer>
	</section>
</template>

<script setup>
// The list of the imported entries of the period, the customer and the state: under their days below 768
// pixels, as one grid from there, with five columns up to 1200 pixels and ten from there. Above it the head of the
// view and the notices, below it the total of all entries, how many are shown and the next page. What each part says is decided in entry_list.js; the entries, their
// order and every total are the server's. There is no checkbox, no selection, no menu and no sorting.
//
// The slot `mapping` is the place of the mapping form of the open entry ({ entry, kind }, the entry as the server
// sent it): a row below the entry from 768 pixels, once outside the days below, where the form is a bottom sheet.
// Without the slot no row is made for it.
// Each entry is found by data-key (the name of its Timesheet) and data-state on its row.
import { computed, inject, nextTick, ref, watch } from "vue";
import {
	columns,
	day_groups,
	empty_list,
	entry_row,
	grid_template,
	list_footer,
	list_summary,
	more_label,
	pending_note,
	unmapped_notice,
} from "../entry_list.js";
import { names_company } from "../connections.js";
import { desk_locale, desk_numbers } from "../format.js";
import { has_filters } from "../route.js";
import { STORE_KEY } from "../store.js";
import EntryRow from "./EntryRow.vue";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);

// Before the first overview the mark counts as switched on, as the totals do; the rows come after it anyway.
const export_mark = computed(() => !state.overview || Boolean(state.overview.export_mark));
const options = computed(() => ({ export_mark: export_mark.value, locale: desk_locale(), numbers: desk_numbers(), name_company: names_company(state) }));
const summary = computed(() => list_summary(state.overview, state.list, state.route, options.value.numbers));
const filtered = computed(() => has_filters(state.route));
const notice = computed(() => unmapped_notice(state.overview, state.route));
const note = computed(() => pending_note(state.overview, state.route));
const empty = computed(() => empty_list(state.route));
const groups = computed(() => day_groups(state.list, options.value));
const rows = computed(() => state.list.entries.map((entry) => entry_row(entry, options.value)));
const shown_columns = computed(() => columns(props.layout, export_mark.value));
// How many columns stand before the one of the duration, below which the total has its hours.
const duration_at = computed(() => shown_columns.value.findIndex((column) => column.key === "duration"));
const footer = computed(() => list_footer(state.overview, state.list, state.route, options.value.numbers));
const has_unmapped = computed(() => Boolean(state.list) && state.list.entries.some((entry) => entry.state === "unmapped"));
const open_entry = computed(() => {
	const form = state.form;
	return (form && state.list && state.list.entries.find((entry) => entry.timesheet === form.timesheet)) || null;
});

// The roving tabindex of the list: exactly one entry is a stop of the Tab key, the one that held the focus last,
// or the first while none did or that one is gone. The arrows move between the entries (keyboard.js).
const tabstop = computed(() => {
	const entries = state.list ? state.list.entries : [];
	const kept = entries.some((entry) => entry.timesheet === state.active_entry);
	return kept ? state.active_entry : entries.length ? entries[0].timesheet : null;
});

function on_focus(event) {
	const row = event.target.closest("[data-key]");
	if (row) store.set_active(row.dataset.key);
}

// The focus the store asks to a row, back to it after its mapping form closed or on to the first of the entries just
// loaded: the row is found by its key once the list has rendered what changed.
watch(
	() => state.focus_request,
	async (request) => {
		if (!request) return;
		await nextTick();
		const row = [...root.value.querySelectorAll("[data-key]")].find((each) => each.dataset.key === request.key);
		if (row) row.focus();
	}
);

// Moves the focus to the first unmapped entry of the pages shown, on the link to its Timesheet.
function focus_first_unmapped() {
	const target = root.value.querySelector('[data-state="unmapped"] a[href]');
	if (target) target.focus();
}
</script>

<style>
.stempelwerk-import__list {
	display: grid;
	align-content: start;
	min-width: 0;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-import__list-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-height: 44px;
	padding: 4px 12px;
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-import__list-summary {
	margin: 0;
	min-width: 0;
	font-weight: 600;
	overflow-wrap: anywhere;
}

.stempelwerk-import__list-order {
	margin-left: 4px;
	color: var(--text-muted);
	font-weight: 400;
	white-space: nowrap;
}

.stempelwerk-import__list-notice {
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 8px 12px;
	background: var(--subtle-fg);
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-import__list-notice-text {
	flex: 1 1 auto;
	min-width: 0;
	overflow-wrap: anywhere;
}

.stempelwerk-import__list-note,
.stempelwerk-import__list-error {
	margin: 0;
	padding: 8px 12px;
	border-bottom: 1px solid var(--border-color);
	font-size: var(--text-sm);
}

.stempelwerk-import__list-note {
	color: var(--text-muted);
}

.stempelwerk-import__list-empty {
	display: grid;
	justify-items: start;
	gap: 8px;
	padding: 24px 12px;
	color: var(--text-muted);
}

.stempelwerk-import__list-empty--positive {
	color: var(--text-color);
}

.stempelwerk-import__list-empty p {
	margin: 0;
}

.stempelwerk-import__day-head {
	position: sticky;
	top: calc(var(--stempelwerk-import-head, 0px) + var(--stempelwerk-import-sticky, 0px));
	z-index: 2;
	display: flex;
	align-items: center;
	justify-content: space-between;
	height: 32px;
	margin: 0;
	padding: 0 12px 0 16px;
	background: var(--subtle-fg);
	border-bottom: 1px solid var(--border-color);
	color: var(--text-muted);
	font-size: var(--text-sm);
	font-weight: 600;
}

/* The day in capitals, the sum beside it as it is written everywhere else. */
.stempelwerk-import__day-head > span:first-child {
	text-transform: uppercase;
}

.stempelwerk-import__day-entries {
	margin: 0;
	padding: 0;
}

/* A row focused by script or reached by a link scrolls clear of what sticks above it. */
.stempelwerk-import__entry {
	scroll-margin-top: calc(var(--stempelwerk-import-head, 0px) + var(--stempelwerk-import-sticky, 0px) + 40px);
}

.stempelwerk-import__grid {
	min-width: 0;
}

.stempelwerk-import__columns {
	min-height: 40px;
	border-bottom: 1px solid var(--border-color);
	color: var(--text-muted);
	font-size: var(--text-sm);
}

/* From 768 to 1200 pixels the cells say what they are; the head of columns is kept for a screen reader only. */
.stempelwerk-import--tablet .stempelwerk-import__columns {
	position: absolute;
	width: 1px;
	height: 1px;
	min-height: 0;
	margin: -1px;
	padding: 0;
	overflow: hidden;
	clip: rect(0 0 0 0);
}

/* From 1200 pixels the card scrolls for itself and the head of columns sticks to its top. */
.stempelwerk-import--desktop .stempelwerk-import__list {
	grid-template-rows: auto;
	min-height: 560px;
	overflow-y: auto;
	/* What sticks at the top and the bottom covers no row the focus brings into view. */
	scroll-padding: 48px 0 92px;
}

.stempelwerk-import--desktop .stempelwerk-import__columns {
	position: sticky;
	top: 0;
	z-index: 2;
	background: var(--card-bg);
}

.stempelwerk-import__form-row {
	background: var(--subtle-fg);
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-import__list-foot {
	min-width: 0;
	border-radius: 0 0 var(--border-radius-lg) var(--border-radius-lg);
	background: var(--card-bg);
}

/* From 1200 pixels the foot sticks to the bottom of the card, so the total stays in view while the rows scroll. */
.stempelwerk-import--desktop .stempelwerk-import__list-foot {
	position: sticky;
	bottom: 0;
	z-index: 2;
	border-top: 1px solid var(--border-color);
}

.stempelwerk-import__total {
	margin: 0;
	border-bottom: 1px solid var(--border-color);
	font-weight: 600;
}

/* From 768 pixels the total stands in the columns of the rows: its name before the duration, its hours below it. */
.stempelwerk-import__list .stempelwerk-import__total.stempelwerk-import__row {
	min-height: 40px;
}

.stempelwerk-import__total.stempelwerk-import__row > span:first-child {
	grid-column: 1 / span var(--stempelwerk-import-total);
}

.stempelwerk-import__total-hours {
	justify-self: end;
	white-space: nowrap;
}

.stempelwerk-import--mobile .stempelwerk-import__total {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-height: 44px;
	padding: 4px 12px 4px 16px;
}

.stempelwerk-import__list-more {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-height: 44px;
	padding: 4px 12px;
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-import__skeleton {
	display: grid;
	gap: 8px;
	padding: 12px;
}

/* Rows in the height of a real row, shown only after 300 ms so a quick answer never flashes them; no shimmer. */
.stempelwerk-import__skeleton-row {
	height: 52px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-import-appear 1ms linear 300ms forwards;
}

.stempelwerk-import--mobile .stempelwerk-import__skeleton-row {
	height: 72px;
}

@keyframes stempelwerk-import-appear {
	to {
		opacity: 1;
	}
}

/* The text beside it wraps, the button does not shrink. */
.stempelwerk-import__notice-show {
	flex: none;
}
</style>
