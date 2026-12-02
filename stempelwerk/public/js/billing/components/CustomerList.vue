<template>
	<div ref="root" class="stempelwerk-billing__customer-list" :aria-busy="state.loading ? 'true' : 'false'">
		<input
			v-model="query"
			type="search"
			class="form-control input-sm stempelwerk-billing__customer-filter"
			:aria-label="__('Filter customers')"
			:placeholder="__('Filter customers')"
		/>
		<div class="stempelwerk-billing__chips" role="group" :aria-label="__('Filter by status')">
			<button
				v-for="chip in view.chips"
				:key="chip.filter"
				type="button"
				class="btn btn-xs stempelwerk-billing__chip"
				:class="chip.active ? 'btn-primary' : 'btn-default'"
				:aria-pressed="chip.active ? 'true' : 'false'"
				@click="store.set_filter(next_filter(state.route.filter, chip.filter))"
			>
				<span>{{ chip.label }}</span> <span class="stempelwerk-billing__chip-count">{{ chip.count }}</span>
			</button>
		</div>

		<div v-if="unreadable" class="stempelwerk-billing__unreadable" role="note" :aria-label="unreadable.heading">
			<p class="stempelwerk-billing__unreadable-title">{{ unreadable.heading }}</p>
			<ul class="stempelwerk-billing__unreadable-list">
				<li v-for="item in unreadable.items" :key="item.timesheet">
					<a :href="item.href">{{ item.timesheet }}</a><span v-if="item.customer"> ({{ item.customer }})</span>: {{ item.text }}
				</li>
			</ul>
			<p v-if="unreadable.more" class="stempelwerk-billing__unreadable-more">{{ unreadable.more }}</p>
		</div>

		<div v-if="state.loading" class="stempelwerk-billing__customer-skeletons" aria-hidden="true">
			<div v-for="index in 5" :key="index" class="stempelwerk-billing__customer-skeleton"></div>
		</div>

		<div v-else-if="!view.matches" class="stempelwerk-billing__customer-empty">
			<p>{{ __("No customer matches the filter.") }}</p>
			<button type="button" class="btn btn-default btn-sm" @click="show_all">{{ __("Show all") }}</button>
		</div>

		<div v-else @keydown="on_key">
			<ul class="stempelwerk-billing__customer-options" role="listbox" :aria-label="__('Customers')">
				<li
					v-if="view.pinned"
					role="option"
					:aria-selected="state.route.customer === UNASSIGNED_KEY ? 'true' : 'false'"
					:tabindex="tab_index(UNASSIGNED_KEY)"
					class="stempelwerk-billing__customer-row stempelwerk-billing__customer-row--pinned"
					:data-key="UNASSIGNED_KEY"
					@click="activate(UNASSIGNED_KEY)"
				>
					<span class="stempelwerk-billing__customer-name"><span class="indicator orange">{{ __("Unmapped") }}</span></span>
					<span class="stempelwerk-billing__customer-amount">{{ hours_text(view.pinned.hours, numbers) || view.pinned.text }}</span>
					<span class="stempelwerk-billing__customer-line">
						<span class="stempelwerk-billing__customer-meta">{{ entries_without_customer(view.pinned.entries) }}</span>
						<span v-if="view.pinned.reasons" class="stempelwerk-billing__customer-meta stempelwerk-billing__customer-reasons">{{ view.pinned.reasons }}</span>
					</span>
				</li>
				<li
					v-for="row in view.rows"
					:key="row.customer"
					role="option"
					:aria-selected="row.customer === state.route.customer ? 'true' : 'false'"
					:tabindex="tab_index(row.customer)"
					class="stempelwerk-billing__customer-row"
					:data-key="row.customer"
					@click="activate(row.customer)"
				>
					<span class="stempelwerk-billing__customer-name" :title="row.customer">{{ row.customer }}</span>
					<span class="stempelwerk-billing__customer-amount">{{ currency_text(row.amount, numbers) }}</span>
					<span class="stempelwerk-billing__customer-line">
						<span class="stempelwerk-billing__customer-meta">{{ hours_text(row.duration.billed_hours_display, numbers) }} · {{ entry_count(row.counts.entries) }}</span>
						<span :class="badge_class(row)">{{ status_badge(row).text }}</span>
					</span>
				</li>
			</ul>

			<button
				v-if="view.quiet.length"
				type="button"
				class="btn btn-link btn-sm stempelwerk-billing__quiet-toggle"
				:aria-expanded="quiet_open ? 'true' : 'false'"
				aria-controls="stempelwerk-billing-quiet"
				@click="quiet_expanded = !quiet_expanded"
			>{{ __("Nothing open ({0})", [view.quiet.length]) }}</button>
			<ul
				v-if="view.quiet.length && quiet_open"
				id="stempelwerk-billing-quiet"
				class="stempelwerk-billing__customer-options"
				role="listbox"
				:aria-label="__('Nothing open')"
			>
				<li
					v-for="row in view.quiet"
					:key="row.customer"
					role="option"
					:aria-selected="row.customer === state.route.customer ? 'true' : 'false'"
					:tabindex="tab_index(row.customer)"
					class="stempelwerk-billing__customer-row"
					:data-key="row.customer"
					@click="activate(row.customer)"
				>
					<span class="stempelwerk-billing__customer-name" :title="row.customer">{{ row.customer }}</span>
					<span class="stempelwerk-billing__customer-line">
						<span class="stempelwerk-billing__customer-meta">{{ entry_count(row.counts.entries) }}</span>
						<span :class="badge_class(row)">{{ status_badge(row).text }}</span>
					</span>
				</li>
			</ul>
		</div>
	</div>
</template>

<script setup>
// The customers of the overview as a listbox: the pinned entry for entries without a customer, the blocked and
// the ready customers in the server's order, and the collapsed group of those with nothing open. Grouping,
// filtering, the chips and the roving focus are decided in customer_list.js; the numbers are the server's,
// only written in the site's format by format.js.
import { computed, inject, nextTick, ref, watch } from "vue";
import {
	UNASSIGNED_KEY,
	customer_view,
	initial_focus,
	move_focus,
	next_filter,
	status_badge,
	unreadable_notice,
} from "../customer_list.js";
import { currency_numbers, currency_text, hours_text } from "../format.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
// The amounts in the currency the overview names.
const numbers = computed(() => currency_numbers(state.overview && state.overview.currency));
const unreadable = computed(() => unreadable_notice(state.overview));
const root = ref(null);
const query = ref("");
const quiet_expanded = ref(false);

const view = computed(() => customer_view(state.overview, { filter: state.route.filter, query: query.value }));
const quiet_open = computed(() => quiet_expanded.value || view.value.quiet_open);

// The options in the order of the page, one flat list for the roving focus across both listboxes.
const keys = computed(() => [
	...(view.value.pinned ? [UNASSIGNED_KEY] : []),
	...view.value.rows.map((row) => row.customer),
	...(quiet_open.value ? view.value.quiet.map((row) => row.customer) : []),
]);
const focus_index = ref(0);
const selected_key = computed(() => state.route.customer);

watch([keys, selected_key], () => (focus_index.value = initial_focus(keys.value, selected_key.value)), {
	immediate: true,
});

function tab_index(key) {
	return keys.value[focus_index.value] === key ? 0 : -1;
}

function entry_count(count) {
	return count === 1 ? __("1 entry") : __("{0} entries", [count]);
}

function entries_without_customer(count) {
	return count === 1 ? __("1 entry without a customer") : __("{0} entries without a customer", [count]);
}

// A dot with its text in the three columns, a pill where the row is narrow (design.md, per viewport).
function badge_class(row) {
	return [props.layout === "desktop" ? "indicator" : "indicator-pill", status_badge(row).indicator].join(" ");
}

// A customer opens; the pinned entry opens the entries without a customer as a selection of its own.
function activate(key) {
	focus_index.value = Math.max(0, keys.value.indexOf(key));
	return store.select_customer(key);
}

// Enter opens the customer and moves the focus to its entries (design.md, "Tastatur"): to the roving row of the
// entry list once it is there. Below 768 pixels the second level opens with the focus on its heading instead
// (design.md, "Fokus"), which the mobile layout sets itself.
async function open_and_enter(key) {
	await activate(key);
	if (props.layout === "mobile") return;
	await nextTick();
	const page = root.value && root.value.closest(".stempelwerk-billing");
	const row = page && page.querySelector('[role="row"][tabindex="0"]');
	if (row) row.focus();
}

function show_all() {
	query.value = "";
	store.set_filter("all");
}

function focus_option(index) {
	focus_index.value = index;
	nextTick(() => {
		const option = root.value && root.value.querySelectorAll('[role="option"]')[index];
		if (option) option.focus();
	});
}

// ↑/↓, Home and End move the focus, Space opens the focused option, Enter opens it and moves on to its entries
// (design.md, "Tastatur").
function on_key(event) {
	if (!event.target || event.target.getAttribute("role") !== "option") return;
	if (event.key === "Enter" || event.key === " ") {
		event.preventDefault();
		if (event.key === "Enter") open_and_enter(event.target.dataset.key);
		else activate(event.target.dataset.key);
		return;
	}
	const target = move_focus(event.key, focus_index.value, keys.value.length);
	if (target === null) return;
	event.preventDefault();
	focus_option(target);
}
</script>

<style>
.stempelwerk-billing__customer-list {
	display: grid;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-billing__chips {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}

/* A gap, not the space between the two spans: on mobile the button is a flex box, which drops that space. */
.stempelwerk-billing__chip {
	display: inline-flex;
	align-items: center;
	gap: 4px;
}

.stempelwerk-billing__chip-count {
	font-variant-numeric: tabular-nums;
}

.stempelwerk-billing__customer-options {
	display: grid;
	gap: 0;
	margin: 0;
	padding: 0;
	list-style: none;
}

/* The row as design.md draws it: the name takes the width and wraps to two lines before it is cut, the amount
   stands right and never breaks, hours and entries follow on the second line, and the status sits beside them while
   it fits and drops to a line of its own when it does not; nothing in the row ever overlaps. */
.stempelwerk-billing__customer-row {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto;
	align-items: baseline;
	gap: 2px 12px;
	min-height: 56px;
	padding: 8px 12px;
	border-bottom: 1px solid var(--border-color);
	cursor: pointer;
	transition: background-color var(--stempelwerk-billing-duration-short) var(--stempelwerk-billing-ease);
}

.stempelwerk-billing--mobile .stempelwerk-billing__customer-row {
	min-height: 64px;
}

.stempelwerk-billing__customer-row:hover {
	background: var(--subtle-fg);
}

.stempelwerk-billing__customer-row[aria-selected="true"] {
	background: var(--subtle-fg);
	box-shadow: inset 3px 0 0 var(--primary);
}

.stempelwerk-billing__customer-name {
	display: -webkit-box;
	min-width: 0;
	overflow: hidden;
	font-weight: 600;
	overflow-wrap: anywhere;
	-webkit-box-orient: vertical;
	-webkit-line-clamp: 2;
	line-clamp: 2;
}

.stempelwerk-billing__customer-amount {
	text-align: right;
	white-space: nowrap;
	font-variant-numeric: tabular-nums;
}

.stempelwerk-billing__customer-line {
	grid-column: 1 / -1;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 2px 8px;
	min-width: 0;
}

.stempelwerk-billing__customer-meta {
	min-width: 0;
	font-size: var(--text-sm);
	color: var(--text-muted);
	font-variant-numeric: tabular-nums;
}

.stempelwerk-billing__customer-reasons {
	flex-basis: 100%;
}

/* The status keeps its reason as text: beside the figures while it fits, else on a line of its own as wide as the
   row. The desk gives a pill a fixed height of 20 px for one word; a reason needs it to grow with its lines. */
.stempelwerk-billing__customer-line > :is(.indicator, .indicator-pill) {
	min-width: 0;
	max-width: 100%;
	margin-left: auto;
	font-size: var(--text-sm);
	text-align: left;
}

.stempelwerk-billing__customer-line > .indicator-pill {
	height: auto;
	min-height: 20px;
	padding-block: 2px;
	border-radius: var(--border-radius);
	white-space: normal;
}

.stempelwerk-billing__quiet-toggle {
	justify-self: start;
	color: var(--text-muted);
}

.stempelwerk-billing__customer-skeletons {
	display: grid;
	gap: 8px;
}

/* Like the page's skeleton: shown only after 300 ms, so a quick answer never flashes it, and it never shimmers. */
.stempelwerk-billing__customer-skeleton {
	height: 56px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-billing-appear 1ms linear 300ms forwards;
}

.stempelwerk-billing__unreadable {
	padding: 8px 12px;
	border: 1px solid var(--border-color);
	border-left: 3px solid var(--orange-500);
	border-radius: var(--border-radius);
	font-size: var(--text-sm);
	overflow-wrap: anywhere;
}

.stempelwerk-billing__unreadable-title {
	margin: 0 0 4px;
	color: var(--text-color);
}

.stempelwerk-billing__unreadable-list,
.stempelwerk-billing__unreadable-more {
	margin: 0;
	padding-left: 16px;
	color: var(--text-muted);
}

.stempelwerk-billing__customer-empty {
	color: var(--text-muted);
}
</style>
