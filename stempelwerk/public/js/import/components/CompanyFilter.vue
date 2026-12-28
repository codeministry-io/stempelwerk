<template>
	<div v-if="offered" ref="root" class="stempelwerk-company" :class="[`stempelwerk-company--${layout || 'desktop'}`, { 'stempelwerk-company--active': chosen }]">
		<button
			ref="trigger"
			type="button"
			class="btn btn-default btn-sm stempelwerk-company__trigger"
			aria-haspopup="dialog"
			:aria-expanded="open ? 'true' : 'false'"
			:aria-controls="panel_id"
			:title="chosen || undefined"
			data-action="company"
			@click="toggle"
		><span class="stempelwerk-company__label">{{ company_label(chosen, layout === "mobile") }}</span></button>
		<button v-if="chosen" type="button" class="btn btn-default btn-sm stempelwerk-company__clear" :aria-label="__('Remove filter {0}', [__('Company')])" @click="remove">
			<span aria-hidden="true">✕</span>
		</button>

		<div v-if="sheet" v-show="open" class="stempelwerk-company__backdrop" aria-hidden="true" @click="close(true)"></div>
		<div
			:id="panel_id"
			role="dialog"
			:aria-modal="sheet ? 'true' : undefined"
			:aria-label="__('Choose a company')"
			:class="sheet ? 'stempelwerk-company__sheet' : 'stempelwerk-company__popover'"
			v-show="open"
			@keydown="on_panel_key"
		>
			<div v-if="sheet" class="stempelwerk-company__grip" aria-hidden="true"></div>
			<ul ref="list" role="listbox" class="stempelwerk-company__options" :aria-label="__('Companies')">
				<li
					v-for="option in options"
					:key="option.value || ''"
					role="option"
					tabindex="-1"
					class="stempelwerk-company__option"
					:aria-selected="option.selected ? 'true' : 'false'"
					@click="choose(option)"
				>{{ option.label }}</li>
			</ul>
		</div>
	</div>
</template>

<script setup>
// The choice of the company, shared by the import overview and the dashboard and built like the customer filter: a
// button that names the chosen company and opens a listbox, in a modal bottom sheet below 768 pixels and in a popover
// from there, and a button that lifts the choice. A user who sees one company gets none (connections.js). There are few
// companies, so there is no search. The store of either page is handed in; it keeps the address and the answers in step.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { chooses_company, company_label, company_options } from "../connections.js";
import { move_focus, selected_index } from "../customer_filter.js";

const props = defineProps({
	store: { type: Object, required: true },
	layout: { type: String, default: null },
	// The page the choice stands on: the desk keeps both pages in one document, so their ids must differ.
	scope: { type: String, default: "import" },
});

const state = props.store.state;
const panel_id = `stempelwerk-company-panel-${props.scope}`;
const root = ref(null);
const trigger = ref(null);
const list = ref(null);
const open = ref(false);

const sheet = computed(() => props.layout === "mobile");
const offered = computed(() => chooses_company(state));
const chosen = computed(() => state.route.company);
const options = computed(() => company_options(state));

function option_elements() {
	return list.value ? [...list.value.querySelectorAll('[role="option"]')] : [];
}

async function show() {
	open.value = true;
	await nextTick();
	const element = option_elements()[Math.max(selected_index(options.value), 0)];
	if (element) element.focus();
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
	close(true);
	props.store.set_company(option.value);
}

// Lifts the choice. The button that did it goes with it, so the focus moves on to the one that stays.
function remove() {
	close(false);
	trigger.value.focus();
	props.store.set_company(null);
}

// ↑/↓, Home and End move between the options, Enter and Space choose, Esc closes and returns the focus. The list is one
// stop of the Tab key: in the modal sheet Tab stays on it, from the popover it goes on and closes it.
function on_panel_key(event) {
	if (event.key === "Escape") {
		event.stopPropagation();
		close(true);
		return;
	}
	if (event.key === "Tab") {
		if (sheet.value) event.preventDefault();
		else close(true);
		return;
	}
	const elements = option_elements();
	const index = elements.indexOf(document.activeElement);
	if ((event.key === "Enter" || event.key === " ") && index >= 0) {
		event.preventDefault();
		choose(options.value[index]);
		return;
	}
	const target = move_focus(event.key, index, elements.length);
	if (target === null) return;
	event.preventDefault();
	elements[target].focus();
}

// A click outside the popover closes it, as the desk's own popovers do.
function on_pointer(event) {
	if (open.value && root.value && !root.value.contains(event.target)) close(false);
}

watch(sheet, () => close(false));

onMounted(() => document.addEventListener("pointerdown", on_pointer));
onBeforeUnmount(() => document.removeEventListener("pointerdown", on_pointer));

defineExpose({ show, close });
</script>

<style>
/* The component stands on both pages, so it takes its accent from whichever holds it. */
.stempelwerk-company {
	--stempelwerk-company-accent: var(--stempelwerk-import-accent, var(--stempelwerk-dashboard-accent));
	position: relative;
	display: flex;
	align-items: center;
	min-width: 0;
}

.stempelwerk-company .stempelwerk-company__trigger {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 0;
	max-width: 260px;
}

/* A long name ends in an ellipsis; the title of the button says it whole. */
.stempelwerk-company__label {
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.stempelwerk-company__trigger::after {
	flex: none;
	content: "▾";
	margin-left: 4px;
	color: var(--text-muted);
}

.stempelwerk-company__clear {
	flex: none;
}

/* A chosen company: the edge in the accent and the name in weight, as a chosen customer. */
.stempelwerk-company--active > .btn {
	border: 1px solid var(--stempelwerk-company-accent);
}

.stempelwerk-company--active > .stempelwerk-company__trigger {
	border-right: 0;
	border-top-right-radius: 0;
	border-bottom-right-radius: 0;
	font-weight: 600;
}

.stempelwerk-company--active > .stempelwerk-company__clear {
	border-top-left-radius: 0;
	border-bottom-left-radius: 0;
}

.stempelwerk-company--active > .btn:focus-visible {
	position: relative;
	z-index: 1;
}

/* Below 768 pixels a chip as wide as its place. */
.stempelwerk-company--mobile {
	flex: 1 1 0;
}

.stempelwerk-company--mobile .stempelwerk-company__trigger {
	flex: 1 1 auto;
	max-width: none;
	border-radius: 22px;
}

.stempelwerk-company--mobile.stempelwerk-company--active > .stempelwerk-company__trigger {
	border-radius: 22px 0 0 22px;
}

.stempelwerk-company--mobile.stempelwerk-company--active > .stempelwerk-company__clear {
	border-radius: 0 22px 22px 0;
}

.stempelwerk-company__popover,
.stempelwerk-company__sheet {
	z-index: 1030;
	overflow-y: auto;
	padding: 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	color: var(--text-color);
}

.stempelwerk-company__popover {
	position: absolute;
	top: calc(100% + 4px);
	left: 0;
	width: 320px;
	max-height: 480px;
	border-radius: var(--border-radius-lg);
	box-shadow: var(--shadow-md);
	animation: stempelwerk-company-fade var(--stempelwerk-import-duration-medium) var(--stempelwerk-import-ease);
}

.stempelwerk-company__sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	max-height: 80vh;
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
	border-radius: var(--border-radius-lg) var(--border-radius-lg) 0 0;
	animation: stempelwerk-company-sheet var(--stempelwerk-import-duration-long) var(--stempelwerk-import-ease);
}

.stempelwerk-company__grip {
	width: 36px;
	height: 4px;
	margin: 0 auto 8px;
	border-radius: 2px;
	background: var(--border-color);
}

.stempelwerk-company__backdrop {
	position: fixed;
	inset: 0;
	z-index: 1029;
	background: var(--text-color);
	opacity: 0.32;
}

.stempelwerk-company__options {
	margin: 0;
	padding: 0;
	list-style: none;
}

.stempelwerk-company__option {
	display: flex;
	align-items: center;
	min-height: 44px;
	padding: 4px 8px;
	border-radius: var(--border-radius);
	overflow-wrap: anywhere;
	cursor: pointer;
}

.stempelwerk-company--mobile .stempelwerk-company__option {
	min-height: 48px;
}

.stempelwerk-company__option:hover,
.stempelwerk-company__option[aria-selected="true"] {
	background: var(--subtle-fg);
}

.stempelwerk-company__option[aria-selected="true"] {
	font-weight: 600;
}

/* The ring of an option lies inside it, since the panel clips what reaches beyond. */
.stempelwerk-company .stempelwerk-company__option.stempelwerk-company__option:focus-visible {
	outline: 2px solid var(--stempelwerk-company-accent);
	outline-offset: -2px;
}

@keyframes stempelwerk-company-fade {
	from {
		opacity: 0;
	}
}

@keyframes stempelwerk-company-sheet {
	from {
		transform: translateY(24px);
		opacity: 0;
	}
}
</style>
