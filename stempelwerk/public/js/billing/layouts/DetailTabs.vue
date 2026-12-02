<template>
	<div v-if="!unassigned" class="stempelwerk-billing__tabs" role="tablist" :aria-label="__('Entries and preview')" @keydown="on_key">
		<button
			v-for="tab in tabs"
			:id="tab.id"
			:key="tab.name"
			type="button"
			role="tab"
			class="btn btn-sm stempelwerk-billing__tab"
			:class="tab.selected ? 'btn-primary' : 'btn-default'"
			:aria-selected="tab.selected ? 'true' : 'false'"
			:aria-controls="PANEL_ID"
			:tabindex="tab.selected ? 0 : -1"
			@click="store.switch_tab(tab.name)"
		>
			{{ tab.label }}
		</button>
	</div>
	<slot name="options" />
	<div v-if="unassigned" class="stempelwerk-billing__tabpanel"><slot name="entries" /></div>
	<div v-else :id="PANEL_ID" role="tabpanel" class="stempelwerk-billing__tabpanel" :aria-labelledby="tab_id(state.route.tab)">
		<slot v-if="state.route.tab === 'preview'" name="preview" />
		<slot v-else name="entries" />
	</div>
</template>

<script setup>
// The tabs "Entries | Preview" of the two layouts below 1200 pixels, where the preview has no column of its own: a
// real tablist with a roving tabindex and automatic activation, the tab kept in the route (tabs.js). Mobile and
// tablet both use this one component, so the tabs are built once; the options between tabs and panel are a slot,
// because the tablet shows them above the tabs and the phone below them.
import { computed, inject, nextTick } from "vue";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";
import { PANEL_ID, entries_count, tab_for_key, tab_id, tab_list } from "../tabs.js";

const store = inject(STORE_KEY);
const state = store.state;

// The pinned "entries without a customer" have no preview, so no tabs either: only their entries.
const unassigned = computed(() => is_unassigned(state.route));
const tabs = computed(() => tab_list(state.route, entries_count(state.overview, state.route.customer)));

function on_key(event) {
	const target = tab_for_key(event.key, state.route.tab);
	if (!target) return;
	event.preventDefault();
	// The focus follows the selection at once; the route and the panel follow when the store has moved.
	Promise.resolve(store.switch_tab(target)).then(() =>
		nextTick(() => {
			const button = document.getElementById(tab_id(target));
			if (button) button.focus();
		})
	);
}
</script>

<style>
.stempelwerk-billing__tabs {
	display: flex;
	gap: 4px;
	padding: 4px;
	background: var(--subtle-fg);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__tab {
	flex: 1 1 0;
	min-width: 0;
}

.stempelwerk-billing__tabpanel {
	display: grid;
	gap: 12px;
	min-width: 0;
}
</style>
