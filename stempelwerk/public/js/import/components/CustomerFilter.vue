<template>
	<div ref="root" class="stempelwerk-import__filter" :class="{ 'stempelwerk-import__filter--active': label.active }">
		<button
			ref="trigger"
			type="button"
			class="btn btn-default btn-sm stempelwerk-import__filter-trigger"
			aria-haspopup="dialog"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="panel_id"
			:title="label.active ? label.text : undefined"
			data-shortcut="customer-filter"
			@click="toggle"
		><span class="stempelwerk-import__filter-label">{{ label.text }}</span></button>
		<button
			v-if="label.active"
			type="button"
			class="btn btn-default btn-sm stempelwerk-import__filter-clear"
			:aria-label="__('Remove filter {0}', [__('Customer')])"
			@click="remove"
		>
			<span aria-hidden="true">✕</span>
		</button>

		<div
			v-if="container === 'sheet'"
			v-show="open"
			class="stempelwerk-import__filter-backdrop"
			aria-hidden="true"
			@click="close(true)"
		></div>
		<div
			:id="panel_id"
			ref="panel"
			role="dialog"
			:aria-modal="container === 'sheet' ? 'true' : undefined"
			:aria-label="__('Filter by customer')"
			:class="`stempelwerk-import__filter-${container}`"
			v-show="open"
			@keydown="on_panel_key"
		>
			<div v-if="container === 'sheet'" class="stempelwerk-import__filter-grip" aria-hidden="true"></div>
			<input
				ref="field"
				v-model="search"
				type="search"
				class="form-control stempelwerk-import__filter-search"
				:placeholder="__('Search customers')"
				:aria-label="__('Search customers')"
				:aria-controls="list_id"
			/>
			<ul :id="list_id" ref="list" role="listbox" class="stempelwerk-import__filter-options" :aria-label="__('Customers')">
				<li
					v-for="option in options"
					:key="option.kind + (option.value || '')"
					role="option"
					tabindex="-1"
					class="stempelwerk-import__filter-option"
					:class="{ 'stempelwerk-import__filter-option--pinned': option.kind === 'none' }"
					:aria-selected="option.selected ? 'true' : 'false'"
					@click="choose(option)"
				>
					<span class="stempelwerk-import__filter-name">
						<span v-if="option.tone" class="indicator" :class="option.tone" aria-hidden="true"></span>
						<span>{{ option.label }}</span>
					</span>
					<span v-if="option.detail" class="stempelwerk-import__filter-detail">{{ option.detail }}</span>
					<span v-if="option.open" class="stempelwerk-import__filter-open">{{ option.open }}</span>
				</li>
			</ul>
			<p v-if="nothing_found" class="stempelwerk-import__filter-hint">{{ __("No customer matches.") }}</p>
		</div>
	</div>
</template>

<script setup>
// The customer filter: a button that names the chosen customer and opens a search field with a listbox, in a
// modal bottom sheet below 768 pixels and in a popover from there. A chosen customer is a chip of two parts in
// every width: its name, which opens the same panel, and a button that removes the filter. The options are the customers of the period
// with "All customers" in front and the entries without a customer pinned (customer_filter.js); choosing one goes
// through the store, which keeps the URL, the totals and the list in step.
// The trigger carries data-shortcut="customer-filter", and `show` is exposed, for the keyboard table to open it.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { customer_options, filter_label, move_focus, selected_index } from "../customer_filter.js";
import { desk_numbers } from "../format.js";
import { layout_traits } from "../layout.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
const panel_id = "stempelwerk-import-filter-panel";
const list_id = "stempelwerk-import-filter-list";

const root = ref(null);
const trigger = ref(null);
const panel = ref(null);
const field = ref(null);
const list = ref(null);
const open = ref(false);
const search = ref("");

const container = computed(() => {
	const traits = layout_traits(props.layout);
	return traits ? traits.container : "popover";
});
const label = computed(() => filter_label(state.overview, state.route, props.layout));
const options = computed(() => customer_options(state.overview, state.route, search.value, desk_numbers()));
const nothing_found = computed(() => Boolean(search.value.trim()) && !options.value.some((option) => option.kind === "customer"));

function option_elements() {
	return list.value ? [...list.value.querySelectorAll('[role="option"]')] : [];
}

// Opens the panel. The search field takes the focus where a keyboard is at hand; in the sheet the chosen option
// does, so the on-screen keyboard does not cover the list before the person asks for it.
async function show() {
	search.value = "";
	open.value = true;
	await nextTick();
	const elements = option_elements();
	const chosen = elements[Math.max(selected_index(options.value), 0)];
	if (container.value === "sheet" && chosen) chosen.focus();
	else if (field.value) field.value.focus();
}

// Closes the panel; the focus goes back to the button that opened it unless the person clicked elsewhere.
function close(return_focus) {
	if (!open.value) return;
	open.value = false;
	if (return_focus && trigger.value) trigger.value.focus();
}

function toggle() {
	if (open.value) close(true);
	else show();
}

function choose(option) {
	store.set_customer(option.value);
	close(true);
}

// Lifts the filter. The button that did it goes with it, so the focus moves on to the one that stays.
function remove() {
	close(false);
	store.set_customer(null);
	trigger.value.focus();
}

// ↑/↓, Home and End move between the options, from the search field too; Enter and Space choose the focused one;
// Esc closes and returns the focus; in the modal sheet Tab stays inside it.
function on_panel_key(event) {
	if (event.key === "Escape") {
		event.stopPropagation();
		close(true);
		return;
	}
	const elements = option_elements();
	const index = elements.indexOf(document.activeElement);
	if (event.key === "Tab") {
		if (container.value !== "sheet") return;
		event.preventDefault();
		const stops = [field.value, elements[Math.max(selected_index(options.value), 0)]].filter(Boolean);
		const next = stops[(stops.indexOf(document.activeElement) + 1) % stops.length] || stops[0];
		if (next) next.focus();
		return;
	}
	if ((event.key === "Enter" || event.key === " ") && index >= 0) {
		event.preventDefault();
		choose(options.value[index]);
		return;
	}
	// Home and End belong to the text while the search field holds the focus.
	if (index < 0 && event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
	const target = move_focus(event.key, index, elements.length);
	if (target === null) return;
	event.preventDefault();
	elements[target].focus();
}

// A click outside the popover closes it, as the desk's own popovers do.
function on_pointer(event) {
	if (open.value && root.value && !root.value.contains(event.target)) close(false);
}

watch(container, () => close(false));

onMounted(() => document.addEventListener("pointerdown", on_pointer));
onBeforeUnmount(() => document.removeEventListener("pointerdown", on_pointer));

defineExpose({ show, close });
</script>

<style>
.stempelwerk-import__filter {
	position: relative;
	display: flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
}

.stempelwerk-import__filter-trigger {
	max-width: 240px;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

/* Below 1200 pixels the trigger is a flex box (Import.vue), in which only a box of its own ends in an ellipsis. */
.stempelwerk-import__filter-label {
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
}

/* The trigger shows a caret after its text, drawn here so the text itself stays the name alone. */
.stempelwerk-import__filter-trigger::after {
	content: "▾";
	flex: none;
	margin-left: 4px;
	color: var(--text-muted);
}

/* A chosen customer: the edge in the accent of the page (Import.vue) and the name in weight. */
.stempelwerk-import__filter--active > .btn {
	border: 1px solid var(--stempelwerk-import-accent);
}

.stempelwerk-import__filter--active {
	gap: 0;
}

.stempelwerk-import__filter--active > .stempelwerk-import__filter-trigger {
	border-right: 0;
	border-top-right-radius: 0;
	border-bottom-right-radius: 0;
	font-weight: 600;
}

.stempelwerk-import__filter--active > .stempelwerk-import__filter-clear {
	border-top-left-radius: 0;
	border-bottom-left-radius: 0;
}

/* The ring of the part that holds the focus lies above the other part. */
.stempelwerk-import__filter--active > .btn:focus-visible {
	position: relative;
	z-index: 1;
}

/* Below 768 pixels the trigger is a chip of at most 136 pixels beside the period; a chosen customer has the room of
   its own row there (MobileLayout.vue). */
.stempelwerk-import--mobile .stempelwerk-import__filter-trigger {
	display: block;
	max-width: 136px;
	border-radius: 22px;
}

.stempelwerk-import--mobile .stempelwerk-import__filter--active > .stempelwerk-import__filter-trigger {
	max-width: 240px;
	border-radius: 22px 0 0 22px;
}

.stempelwerk-import--mobile .stempelwerk-import__filter--active > .stempelwerk-import__filter-clear {
	border-radius: 0 22px 22px 0;
}

.stempelwerk-import__filter-popover,
.stempelwerk-import__filter-sheet {
	z-index: 1030;
	display: grid;
	grid-template-rows: auto auto minmax(0, 1fr);
	gap: 8px;
	padding: 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	color: var(--text-color);
}

.stempelwerk-import__filter-popover {
	position: absolute;
	top: calc(100% + 4px);
	left: 0;
	grid-template-rows: auto minmax(0, 1fr);
	width: 320px;
	max-height: 480px;
	border-radius: var(--border-radius-lg);
	animation: stempelwerk-import-fade var(--stempelwerk-import-duration-medium) var(--stempelwerk-import-ease);
}

.stempelwerk-import__filter-sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	max-height: 80vh;
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
	border-radius: var(--border-radius-lg) var(--border-radius-lg) 0 0;
	animation: stempelwerk-import-sheet var(--stempelwerk-import-duration-long) var(--stempelwerk-import-ease);
}

.stempelwerk-import__filter-grip {
	justify-self: center;
	width: 36px;
	height: 4px;
	border-radius: 2px;
	background: var(--border-color);
}

.stempelwerk-import__filter-backdrop {
	position: fixed;
	inset: 0;
	z-index: 1029;
	background: var(--text-color);
	opacity: 0.32;
}

.stempelwerk-import__filter-options {
	margin: 0;
	padding: 0;
	overflow-y: auto;
	list-style: none;
}

.stempelwerk-import__filter-option {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto;
	align-items: center;
	column-gap: 8px;
	min-height: 44px;
	padding: 4px 8px;
	border-radius: var(--border-radius);
	cursor: pointer;
}

.stempelwerk-import--mobile .stempelwerk-import__filter-option {
	min-height: 48px;
}

.stempelwerk-import__filter-option:hover,
.stempelwerk-import__filter-option[aria-selected="true"] {
	background: var(--subtle-fg);
}

.stempelwerk-import__filter-option[aria-selected="true"] .stempelwerk-import__filter-name {
	font-weight: 600;
}

.stempelwerk-import__filter-name {
	display: flex;
	grid-column: 1;
	align-items: center;
	gap: 4px;
	min-width: 0;
}

.stempelwerk-import__filter-name > span:last-child {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.stempelwerk-import__filter-detail {
	grid-column: 1;
	font-size: var(--text-sm);
	color: var(--text-muted);
}

.stempelwerk-import__filter-open {
	grid-row: 1 / span 2;
	grid-column: 2;
	font-size: var(--text-sm);
	font-weight: 600;
}

.stempelwerk-import__filter-hint {
	margin: 0;
	padding: 8px;
	font-size: var(--text-sm);
	color: var(--text-muted);
}

@keyframes stempelwerk-import-fade {
	from {
		opacity: 0;
	}
}

@keyframes stempelwerk-import-sheet {
	from {
		transform: translateY(24px);
		opacity: 0;
	}
}
</style>
