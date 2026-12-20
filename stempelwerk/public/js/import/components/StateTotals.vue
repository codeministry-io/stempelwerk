<template>
	<div class="stempelwerk-import__totals" data-region="totals" role="group" :aria-label="__('Entries by state')">
		<button
			v-for="tile in tiles"
			:key="tile.key"
			type="button"
			class="stempelwerk-import__tile"
			:class="{
				'stempelwerk-import__tile--quiet': tile.quiet,
				'stempelwerk-import__tile--strong': tile.strong,
				'stempelwerk-import__tile--group': tile.starts_group,
			}"
			:data-state="tile.key"
			:aria-pressed="tile.pressed ? 'true' : 'false'"
			:title="tile.title"
			@click="store.toggle_state(tile.key)"
		>
			<span class="stempelwerk-import__tile-label">
				<span v-if="tile.tone" class="indicator" :class="tile.tone" aria-hidden="true"></span>
				<span>{{ tile.label }}</span>
			</span>
			<!-- From 768 to 1200 pixels the count carries its word; the narrow and the wide tile show the number alone. -->
			<span v-if="layout === 'tablet'" class="stempelwerk-import__tile-value">
				<span class="stempelwerk-import__tile-count">{{ tile.entries }}</span>
				<span v-if="tile.entries" aria-hidden="true">·</span>
				<span class="stempelwerk-import__tile-hours">{{ tile.hours }}</span>
			</span>
			<span v-else class="stempelwerk-import__tile-value">
				<span class="stempelwerk-import__tile-count">{{ tile.count }}</span>
				<span class="stempelwerk-import__tile-hours">{{ tile.hours }}</span>
			</span>
		</button>
	</div>
</template>

<script setup>
// The totals of entries and hours per state, each tile also the filter of the list for its state. The same
// component in every width: five tiles in three rows below 768 pixels, six in one row from there, and none of the
// export mark while the mark is switched off. What a tile shows is decided in state_totals.js; the numbers are the
// server's and follow the period and the customer, never the state.
import { computed, inject } from "vue";
import { desk_numbers } from "../format.js";
import { layout_traits } from "../layout.js";
import { state_tiles } from "../state_totals.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;

const tiles = computed(() => {
	const traits = layout_traits(props.layout);
	return state_tiles(state.overview, state.route, {
		all_tile: traits ? traits.all_tile : true,
		numbers: desk_numbers(),
	});
});
</script>

<style>
.stempelwerk-import__totals {
	display: flex;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-import__tile {
	display: grid;
	flex: 1 1 0;
	align-content: center;
	gap: 4px;
	min-width: 0;
	height: 64px;
	padding: 8px 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	color: var(--text-color);
	font-size: var(--text-sm);
	text-align: left;
	transition: background-color var(--stempelwerk-import-duration-short) var(--stempelwerk-import-ease);
}

.stempelwerk-import__tile:hover {
	background: var(--subtle-fg);
}

/* The pressed tile: its border and one more pixel inside it in the accent of the page (Import.vue). */
.stempelwerk-import__tile[aria-pressed="true"] {
	border-color: var(--stempelwerk-import-accent);
	box-shadow: inset 0 0 0 1px var(--stempelwerk-import-accent);
}

.stempelwerk-import__tile-label {
	display: flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	color: var(--text-muted);
	white-space: nowrap;
}

.stempelwerk-import__tile-label > span:last-child {
	overflow: hidden;
	text-overflow: ellipsis;
}

.stempelwerk-import__tile-value {
	display: flex;
	align-items: baseline;
	gap: 8px;
	min-width: 0;
	min-height: 1.4em;
	white-space: nowrap;
}

.stempelwerk-import__tile-count {
	font-weight: 600;
}

.stempelwerk-import__tile-hours {
	color: var(--text-muted);
}

/* The rule is quiet, the deviation is set in weight; zeros are muted so an empty period does not shout. */
.stempelwerk-import__tile--strong .stempelwerk-import__tile-label {
	color: var(--text-color);
	font-weight: 600;
}

.stempelwerk-import__tile--quiet .stempelwerk-import__tile-count {
	color: var(--text-muted);
	font-weight: 400;
}

/* Below 768 pixels: two tiles a row, the mapping above the export mark, and the last of an odd number takes a row. */
.stempelwerk-import--mobile .stempelwerk-import__totals {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
}

.stempelwerk-import--mobile .stempelwerk-import__tile:last-child:nth-child(odd) {
	grid-column: 1 / -1;
}

/* From 768 pixels the groups (all, mapping, export mark) stand 16 pixels apart instead of 8. */
.stempelwerk-import--tablet .stempelwerk-import__tile--group {
	margin-left: 8px;
}

.stempelwerk-import--tablet .stempelwerk-import__tile-value {
	gap: 4px;
}

/* From 1200 pixels: 56 pixels high, the count in the larger type, 24 pixels between the groups. */
.stempelwerk-import--desktop .stempelwerk-import__tile {
	gap: 0;
	height: 56px;
	padding: 4px 12px;
}

.stempelwerk-import--desktop .stempelwerk-import__tile--group {
	margin-left: 16px;
}

.stempelwerk-import--desktop .stempelwerk-import__tile-count {
	font-size: var(--text-lg);
}
</style>
