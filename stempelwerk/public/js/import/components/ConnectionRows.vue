<template>
	<div ref="root" class="stempelwerk-connections" :class="`stempelwerk-connections--${layout || 'desktop'}`">
		<ul class="stempelwerk-connections__rows" :aria-label="__('Connections')">
			<li v-for="row in shown.rows" :key="row.company" class="stempelwerk-connections__row" tabindex="-1" :data-company="row.company">
				<span class="indicator" :class="row.indicator" aria-hidden="true"></span>
				<div class="stempelwerk-connections__text">
					<span class="stempelwerk-connections__name">{{ row.company }}</span>
					<span v-if="row.text">{{ row.text }}</span>
					<span v-if="row.detail" class="stempelwerk-connections__detail">{{ row.detail }}</span>
				</div>
				<button
					v-if="row.retry && can_fetch"
					type="button"
					class="btn btn-default btn-sm stempelwerk-connections__retry"
					data-retry="company"
					:aria-label="__('Retry {0}', [row.company])"
					:aria-disabled="row.busy ? 'true' : undefined"
					:aria-busy="row.busy ? 'true' : 'false'"
					@click="store.fetch_now(row.company)"
				>{{ __("Retry") }}</button>
			</li>
		</ul>
		<button v-if="shown.more" type="button" class="btn btn-default btn-sm stempelwerk-connections__more" :aria-expanded="open ? 'true' : 'false'" @click="open = !open">{{ shown.more }}</button>
	</div>
</template>

<script setup>
// One row per connection of what is chosen: its company, how its last fetch went and, where that failed, the way to try
// it again. The dashboard shows the rows in its card, the import overview behind "Details". What a row says, in which
// order they stand and how many of them stand open is decided in fetch_status.js and connections.js. While its fetch
// runs, the button of a row stays and keeps the focus, marked as disabled; the store starts no second one. When the fetch
// went well the button goes, and its row takes the focus, so it does not fall out of the dialog the rows may stand in.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { connection_rows, visible_rows } from "../fetch_status.js";
import { relative_time } from "../format.js";

const props = defineProps({
	store: { type: Object, required: true },
	layout: { type: String, default: null },
	// Whether the user may ask for a fetch at all.
	can_fetch: { type: Boolean, default: true },
});

const root = ref(null);
const open = ref(false);
// Ticks once a minute, so "12 minutes ago" moves on while the page stays open.
const minute = ref(0);
let timer = null;

const shown = computed(() => {
	minute.value;
	return visible_rows(connection_rows(props.store.state, relative_time), props.layout, open.value);
});

watch(
	shown,
	async () => {
		const row = root.value && root.value.contains(document.activeElement) ? document.activeElement.closest("[data-company]") : null;
		if (!row) return;
		await nextTick();
		if (!root.value || root.value.contains(document.activeElement)) return;
		const next = row.isConnected ? row : root.value.querySelector("[data-company]");
		if (next) next.focus();
	},
	{ flush: "pre" }
);

onMounted(() => {
	timer = setInterval(() => (minute.value += 1), 60000);
});
onBeforeUnmount(() => clearInterval(timer));
</script>

<style>
.stempelwerk-connections {
	min-width: 0;
	font-size: var(--text-sm);
}

.stempelwerk-connections__rows {
	margin: 0;
	padding: 0;
	list-style: none;
}

.stempelwerk-connections__row {
	display: flex;
	align-items: center;
	gap: 8px;
	min-height: 32px;
	padding: 4px 0;
	border-top: 1px solid var(--border-color);
}

/* In a dialog nothing stands above the first row. */
[role="dialog"] .stempelwerk-connections__row:first-child {
	border-top: 0;
}

/* The name, how its fetch went and its counts in one line where there is room, below each other on a phone. */
.stempelwerk-connections__text {
	display: flex;
	flex: 1 1 0;
	flex-wrap: wrap;
	column-gap: 12px;
	min-width: 0;
	line-height: 1.5;
	overflow-wrap: anywhere;
}

.stempelwerk-connections--mobile .stempelwerk-connections__text {
	flex-direction: column;
}

.stempelwerk-connections__name {
	font-weight: 600;
}

.stempelwerk-connections__detail {
	color: var(--text-muted);
	font-weight: 600;
}

.stempelwerk-connections .indicator {
	display: inline-flex;
	flex: none;
}

.stempelwerk-connections .indicator::before {
	flex: none;
	margin: 0;
}

.stempelwerk-connections__retry {
	flex: none;
}

.stempelwerk-connections__retry[aria-disabled="true"] {
	cursor: default;
	opacity: 0.6;
}

.stempelwerk-connections__more {
	margin-top: 4px;
}
</style>
