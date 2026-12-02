<template>
	<div ref="root" class="stempelwerk-billing__entry-list">
		<div v-if="state.customer_error && !answer" class="alert alert-danger stempelwerk-billing__inline-error" role="alert">
			<span>{{ state.customer_error }}</span>
			<button type="button" class="btn btn-default btn-xs" @click="store.load_customer()">{{ __("Try again") }}</button>
		</div>

		<div v-else-if="!answer" class="stempelwerk-billing__entry-skeletons" role="status" :aria-label="__('Loading the entries…')">
			<div v-for="index in 4" :key="index" class="stempelwerk-billing__entry-skeleton" aria-hidden="true"></div>
		</div>

		<template v-else>
			<!-- Entries the user may not read are counted by the server, never sent: there is nothing to go to. -->
			<p v-if="view.hidden" class="stempelwerk-billing__banner stempelwerk-billing__hidden-entries" role="note">{{ view.hidden_text }}</p>
			<p v-if="!view.keys.length && !view.hidden" class="stempelwerk-billing__hint">
				{{ __("This customer has no open entries in the period.") }}
			</p>
		</template>

		<template v-if="answer && view.keys.length">
			<div v-if="view.unmapped" class="stempelwerk-billing__banner" role="note">
				<span>{{ view.banner }}</span>
				<button type="button" class="btn btn-default btn-xs" @click="store.request_focus(view.first_unmapped)">
					{{ __("Go to the first") }}
				</button>
			</div>

			<div
				v-if="summary.count"
				class="stempelwerk-billing__selection-bar"
				role="toolbar"
				:aria-label="__('Selection')"
			>
				<span class="stempelwerk-billing__selection-count">{{ line }}</span>
				<button
					v-if="summary.exclude.length"
					type="button"
					class="btn btn-default btn-sm"
					aria-haspopup="dialog"
					@click="store.open_exclude(summary.exclude)"
				>{{ __("Exclude…") }}</button>
				<button
					v-if="summary.include.length"
					type="button"
					class="btn btn-default btn-sm"
					@click="store.include(summary.include)"
				>{{ __("Take back in") }}</button>
				<button v-if="summary.map" type="button" class="btn btn-default btn-sm" @click="store.open_mapping(summary.map)">
					{{ __("Map…") }}
				</button>
				<button type="button" class="btn btn-default btn-sm" :aria-label="__('Clear the selection')" @click="store.clear_selection()">
					✕
				</button>
			</div>
			<div v-else-if="view.selectable.length" class="stempelwerk-billing__list-head">
				<button
					type="button"
					role="checkbox"
					class="stempelwerk-billing__checkbox"
					:aria-checked="{ none: 'false', some: 'mixed', all: 'true' }[head]"
					:aria-label="__('Select all entries')"
					@click="store.select(toggle_all(model, view.selectable))"
				>
					<span class="stempelwerk-billing__checkbox-box" aria-hidden="true"></span>
				</button>
				<span>{{ __("All ({0})", [view.selectable.length]) }}</span>
			</div>

			<div
				class="stempelwerk-billing__entries"
				role="grid"
				aria-multiselectable="true"
				:aria-label="__('Entries')"
				:aria-busy="state.changing ? 'true' : 'false'"
				@keydown="on_key"
			>
				<template v-for="row in view.rows" :key="row.key">
					<EntryRow
						:row="row"
						:selected="selected.has(row.key)"
						:focusable="stops.has(row.key)"
						@toggle="(range) => toggle_row(row.key, range)"
						@exclude="store.open_exclude([row.key])"
						@map="store.open_mapping(row.key)"
						@focusin="focused = row.key"
					/>
					<div v-if="map_open(row.key)" role="row" class="stempelwerk-billing__entry-form">
						<div role="gridcell">
							<MappingForm :layout="layout" />
						</div>
					</div>
				</template>
			</div>

			<div v-if="view.excluded.length" class="stempelwerk-billing__excluded">
				<button
					type="button"
					class="btn btn-link btn-sm stempelwerk-billing__excluded-toggle"
					:aria-expanded="excluded_open ? 'true' : 'false'"
					aria-controls="stempelwerk-billing-excluded"
					@click="excluded_open = !excluded_open"
				>{{ excluded_heading(view.excluded.length) }}</button>
				<div
					v-show="excluded_open"
					id="stempelwerk-billing-excluded"
					class="stempelwerk-billing__entries"
					role="grid"
					aria-multiselectable="true"
					:aria-label="excluded_heading(view.excluded.length)"
					@keydown="on_key"
				>
					<EntryRow
						v-for="row in view.excluded"
						:key="row.key"
						:row="row"
						:selected="selected.has(row.key)"
						:focusable="stops.has(row.key)"
						@toggle="(range) => toggle_row(row.key, range)"
						@include="include_row(row.key)"
						@focusin="focused = row.key"
					/>
				</div>
			</div>
		</template>

		<ExcludeForm v-show="state.form && state.form.kind === 'exclude'" :layout="layout" @done="after_exclude" />
	</div>
</template>

<script setup>
// The entries of the open customer as a grid with a roving focus: the notice of unmapped entries, the header
// checkbox with three states that turns into the action bar once something is selected, the rows, the mapping
// form below the row it maps, and the collapsed group of excluded entries at the end. The rows and the selection
// are decided in entry_list.js; every change goes through the store, which talks to the server.
import { computed, inject, nextTick, ref, watch } from "vue";
import { selection_key, selection_line } from "../selection_total.js";
import { debounce } from "../splitter.js";
import {
	entry_source,
	entry_view,
	excluded_heading,
	extend_range,
	focus_after,
	header_state,
	key_command,
	move_focus,
	prune,
	selection_summary,
	tab_stops,
	toggle,
	toggle_all,
} from "../entry_list.js";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";
import EntryRow from "./EntryRow.vue";
import ExcludeForm from "./ExcludeForm.vue";
import MappingForm from "./MappingForm.vue";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const excluded_open = ref(false);
// How long the list waits after the last change of the selection before it asks the server for the sum.
const TOTAL_DELAY = 250;

const answer = computed(() => entry_source(state));
const view = computed(() => entry_view(answer.value, { unassigned: is_unassigned(state.route) }));
const model = computed(() => ({ selection: state.selection || [], anchor: state.anchor || null }));
const selected = computed(() => new Set(model.value.selection));
const summary = computed(() => selection_summary(model.value.selection, view.value));
const head = computed(() => header_state(model.value.selection, view.value.selectable));
// The keys the focus can move over: the excluded group only while it is open.
const order = computed(() => [...view.value.rows.map((row) => row.key), ...(excluded_open.value ? view.value.excluded.map((row) => row.key) : [])]);
const focused = ref(null);
// One tab stop in the list and one in the open excluded group (entry_list.js, tab_stops).
const stops = computed(() =>
	tab_stops(
		view.value.rows.map((row) => row.key),
		excluded_open.value ? view.value.excluded.map((row) => row.key) : [],
		focused.value
	)
);

watch(
	order,
	(keys) => {
		if (!keys.includes(focused.value)) focused.value = keys[0] || null;
		const kept = prune(model.value, view.value.selectable);
		if (kept.selection.length !== model.value.selection.length) store.select(kept);
	},
	{ immediate: true }
);

// The sum of the selection is the server's (selection_total.js): asked a moment after the last change, only the
// answer for the selection still current kept; until it is known the bar shows the count alone.
const line = computed(() =>
	selection_line(summary.value.count, state.selection_total, selection_key(model.value.selection, state.route.rule))
);
const ask_total = debounce(() => store.load_selection_total(), TOTAL_DELAY);
watch(
	() => [model.value.selection.join("|"), state.route.rule],
	() => ask_total.call()
);

// The action bar is announced when it appears and when its count or its sum changes, so a screen reader hears it too.
watch(line, (text, before) => {
	if (summary.value.count && text !== before) store.announce(text);
});

function map_open(key) {
	return Boolean(state.form && state.form.kind === "map" && state.form.reference === key);
}

function focus_row(key) {
	if (!key) return;
	if (view.value.excluded.some((row) => row.key === key)) excluded_open.value = true;
	focused.value = key;
	nextTick(() => {
		const element = root.value && root.value.querySelector(`[role="row"][data-key="${CSS.escape(key)}"]`);
		if (element) element.focus();
	});
}

watch(
	() => state.focus_request,
	(key) => {
		if (!key) return;
		focus_row(key);
		store.request_focus(null);
	}
);

// "Take back in" on a row: the row moves into the list as a new element, and the focus goes with it.
async function include_row(key) {
	if (await store.include([key])) focus_row(key);
}

// Selecting acts on the selectable keys only (entry_list.js, entry_view): Space on a stale row, which has no
// checkbox, moves nothing into the selection, so the action bar and the server's sum never see it.
function toggle_row(key, range) {
	focused.value = key;
	store.select(toggle(model.value, key, view.value.selectable, range));
}

// Where the focus stood when the exclusion opened, in the order of that moment. By the time the server confirmed it,
// the excluded rows have left the list and the focus with them (the watch on `order` already moved `focused` to the
// first row), so the next entry is only found in the order from before.
const before_exclude = ref(null);
watch(
	() => Boolean(state.form && state.form.kind === "exclude"),
	(open) => {
		if (open) before_exclude.value = { order: [...order.value], current: focused.value };
	}
);

// After an exclusion the focus moves on to the next entry, else the one before, else the heading of the list
// itself; never to the body, where the keyboard would lose its place.
function after_exclude(references) {
	const before = before_exclude.value || { order: order.value, current: focused.value };
	before_exclude.value = null;
	const target = focus_after(before.order, references, before.current);
	if (target) return focus_row(target);
	nextTick(() => {
		const page = root.value && root.value.closest(".stempelwerk-billing");
		const heading = page && page.querySelector(".stempelwerk-billing__customer");
		if (heading) heading.focus();
	});
}

function on_key(event) {
	if (!event.target || event.target.getAttribute("role") !== "row") return;
	const keys = order.value;
	const index = keys.indexOf(focused.value);
	const command = key_command(event);
	if (command) {
		event.preventDefault();
		if (command === "toggle") toggle_row(focused.value, event.shiftKey);
		else if (command === "all") store.select(toggle_all(model.value, view.value.selectable));
		else if (command === "clear") store.clear_selection();
		else {
			// The focus walks every row, the range only the selectable ones (entry_list.js, extend_range).
			const extended = extend_range(model.value, focused.value, command === "extend_down" ? 1 : -1, keys, view.value.selectable);
			if (!extended) return;
			store.select(extended.model);
			focus_row(extended.focus);
		}
		return;
	}
	const target = move_focus(event.key, index, keys.length);
	if (target === null) return;
	event.preventDefault();
	focus_row(keys[target]);
}
</script>

<style>
.stempelwerk-billing__entry-list {
	display: grid;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-billing__banner,
.stempelwerk-billing__selection-bar,
.stempelwerk-billing__list-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
	min-height: 44px;
}

.stempelwerk-billing__banner {
	padding: 8px 12px;
	border-left: 3px solid var(--orange-500);
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
}

.stempelwerk-billing__selection-bar {
	position: sticky;
	top: 0;
	z-index: 1;
	padding: 4px 8px;
	background: var(--fg-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__selection-count {
	font-weight: 600;
	margin-right: auto;
}

.stempelwerk-billing__entries {
	display: grid;
	border-top: 1px solid var(--border-color);
}

.stempelwerk-billing__entry-form {
	padding: 8px 8px 12px 44px;
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-billing__entry-skeletons {
	display: grid;
	gap: 8px;
}

.stempelwerk-billing__entry-skeleton {
	height: 52px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
}

.stempelwerk-billing__excluded-toggle {
	padding-left: 0;
}
</style>
