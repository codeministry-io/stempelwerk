<template>
	<div
		role="row"
		class="stempelwerk-billing__entry"
		:class="`stempelwerk-billing__entry--${row.state}`"
		:aria-selected="row.selectable ? (selected ? 'true' : 'false') : undefined"
		:tabindex="focusable ? 0 : -1"
		:data-key="row.key"
	>
		<span role="gridcell" class="stempelwerk-billing__entry-check">
			<button
				v-if="row.selectable"
				type="button"
				role="checkbox"
				class="stempelwerk-billing__checkbox"
				:aria-checked="selected ? 'true' : 'false'"
				:aria-label="__('Select the entry of {0}', [label])"
				tabindex="-1"
				@click="emit('toggle', $event.shiftKey)"
			>
				<span class="stempelwerk-billing__checkbox-box" aria-hidden="true"></span>
			</button>
		</span>
		<span role="gridcell" class="stempelwerk-billing__entry-content">
			<span class="stempelwerk-billing__entry-line">{{ [row.day, row.person].filter(Boolean).join(" · ") }}</span>
			<span v-if="row.context" class="stempelwerk-billing__entry-context">{{ row.context }}</span>
			<span class="stempelwerk-billing__entry-description" :title="row.description">{{ row.description }}</span>
			<span v-if="row.notice" class="stempelwerk-billing__entry-notice">{{ row.notice }}</span>
			<span v-if="row.state === 'excluded'" class="indicator-pill gray stempelwerk-billing__entry-reason">
				{{ __("Excluded: {0}", [row.exclusion_reason]) }}
			</span>
			<span v-if="row.state === 'stale'" class="indicator-pill gray stempelwerk-billing__entry-reason">{{ __("Not billed") }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-billing__entry-durations">
			<span class="stempelwerk-billing__entry-billed" :aria-label="__('Billed {0}', [row.billed])">{{ row.billed }}</span>
			<span
				v-if="row.difference"
				class="stempelwerk-billing__entry-recorded"
				:aria-label="__('Recorded {0}, difference {1}', [row.recorded, row.difference])"
			>{{ row.recorded }} ({{ row.difference }})</span>
		</span>
		<span role="gridcell" class="stempelwerk-billing__entry-actions">
			<button
				v-if="row.state === 'excluded'"
				type="button"
				class="btn btn-default btn-xs"
				tabindex="-1"
				@click="emit('include')"
			>{{ __("Take back in") }}</button>
			<!-- A stale row has nothing to act on: it clears itself once Kimai and ERPNext agree. -->
			<template v-else-if="row.selectable">
				<button
					v-if="row.state === 'unmapped'"
					type="button"
					class="btn btn-default btn-xs stempelwerk-billing__entry-map"
					tabindex="-1"
					@click="emit('map')"
				>{{ __("Map") }}</button>
				<button
					ref="trigger"
					type="button"
					class="btn btn-default btn-xs stempelwerk-billing__entry-more"
					aria-haspopup="menu"
					:aria-expanded="menu_open ? 'true' : 'false'"
					:aria-label="__('More actions for the entry of {0}', [label])"
					tabindex="-1"
					@click="menu_open = !menu_open"
				>⋯</button>
				<span v-show="menu_open" class="stempelwerk-billing__menu" role="menu" @keydown.esc.stop="close_menu">
					<button type="button" role="menuitem" class="stempelwerk-billing__menu-item" @click="choose('exclude')">
						{{ __("Exclude…") }}
					</button>
					<button
						type="button"
						role="menuitem"
						class="stempelwerk-billing__menu-item"
						:aria-disabled="row.state === 'unmapped' ? 'false' : 'true'"
						@click="row.state === 'unmapped' && choose('map')"
					>{{ __("Map") }}</button>
				</span>
			</template>
		</span>
	</div>
</template>

<script setup>
// One entry of the list: the selection checkbox, the day, the person, project and activity, the description, what
// is missing as text, the billed duration with the recorded one and the difference, and the overflow menu. The
// row decides nothing; it shows the row of entry_list.js and tells the list what was chosen. Nothing hangs on hover.
import { computed, nextTick, ref } from "vue";

const props = defineProps({
	row: { type: Object, required: true },
	selected: { type: Boolean, default: false },
	focusable: { type: Boolean, default: false },
});
const emit = defineEmits(["toggle", "exclude", "map", "include"]);

const menu_open = ref(false);
const trigger = ref(null);
const label = computed(() => [props.row.day, props.row.description || props.row.context].filter(Boolean).join(" "));

function close_menu() {
	menu_open.value = false;
	nextTick(() => trigger.value && trigger.value.focus());
}

function choose(action) {
	menu_open.value = false;
	emit(action);
}
</script>

<style>
.stempelwerk-billing__entry {
	position: relative;
	display: grid;
	grid-template-columns: 44px minmax(0, 1fr) auto auto;
	align-items: start;
	gap: 4px 8px;
	min-height: 52px;
	padding: 8px 8px 8px 0;
	border-bottom: 1px solid var(--border-color);
	border-left: 3px solid transparent;
}

.stempelwerk-billing__entry[aria-selected="true"] {
	background: var(--subtle-fg);
}

/* The orange edge of an unmapped entry, always together with the missing part as text. */
.stempelwerk-billing__entry--unmapped {
	border-left-color: var(--orange-500);
}

/* Excluded and stale rows are left out and not billed: muted, the billed duration struck through, always with
   their sentence or pill as text beside it. */
.stempelwerk-billing__entry--excluded,
.stempelwerk-billing__entry--stale {
	color: var(--text-muted);
}

.stempelwerk-billing__entry--excluded .stempelwerk-billing__entry-billed,
.stempelwerk-billing__entry--stale .stempelwerk-billing__entry-billed {
	text-decoration: line-through;
}

/* An entry of another company blocks the draft like an unmapped one, so it carries the same edge with its text. */
.stempelwerk-billing__entry--other_company {
	border-left-color: var(--orange-500);
}

.stempelwerk-billing__entry-check {
	display: flex;
	justify-content: center;
}

/* The checkbox has a 44 px hit area around its visible box. */
.stempelwerk-billing__checkbox {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 44px;
	height: 44px;
	margin: -10px 0;
	padding: 0;
	border: 0;
	background: none;
}

.stempelwerk-billing__checkbox-box {
	width: 16px;
	height: 16px;
	border: 1px solid var(--text-muted);
	border-radius: 4px;
	background: var(--card-bg);
}

.stempelwerk-billing__checkbox[aria-checked="true"] .stempelwerk-billing__checkbox-box,
.stempelwerk-billing__checkbox[aria-checked="mixed"] .stempelwerk-billing__checkbox-box {
	border-color: var(--primary);
	background: var(--primary);
	box-shadow: inset 0 0 0 3px var(--card-bg);
}

.stempelwerk-billing__checkbox[aria-checked="mixed"] .stempelwerk-billing__checkbox-box {
	box-shadow: inset 0 5px 0 0 var(--card-bg), inset 0 -5px 0 0 var(--card-bg);
}

.stempelwerk-billing__entry-content {
	display: grid;
	gap: 2px;
	min-width: 0;
}

.stempelwerk-billing__entry-context,
.stempelwerk-billing__entry-recorded {
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__entry-description {
	display: -webkit-box;
	overflow: hidden;
	-webkit-line-clamp: 2;
	-webkit-box-orient: vertical;
}

.stempelwerk-billing__entry-notice {
	font-size: var(--text-sm);
	font-weight: 600;
}

.stempelwerk-billing__entry-reason {
	justify-self: start;
}

.stempelwerk-billing__entry-durations {
	display: grid;
	justify-items: end;
	gap: 2px;
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}

.stempelwerk-billing__entry-actions {
	position: relative;
	display: flex;
	gap: 4px;
	align-items: center;
}

.stempelwerk-billing__entry-actions .btn {
	min-width: 24px;
	min-height: 24px;
}

.stempelwerk-billing__menu {
	position: absolute;
	z-index: 2;
	top: 100%;
	right: 0;
	display: grid;
	min-width: 160px;
	padding: 4px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__menu-item {
	min-height: 44px;
	padding: 4px 12px;
	border: 0;
	background: none;
	color: var(--text-color);
	text-align: left;
}

.stempelwerk-billing__menu-item[aria-disabled="true"] {
	color: var(--text-muted);
}
</style>
