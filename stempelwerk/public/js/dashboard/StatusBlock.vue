<template>
	<section class="stempelwerk-dashboard__card stempelwerk-dashboard__status" :class="{ 'stempelwerk-dashboard__status--several': several }" aria-labelledby="stempelwerk-dashboard-status">
		<h2 id="stempelwerk-dashboard-status" class="stempelwerk-dashboard__unseen" tabindex="-1">{{ __("Status of the import") }}</h2>
		<div v-if="!state.known" class="stempelwerk-dashboard__text" aria-hidden="true">
			<span class="stempelwerk-dashboard__shape stempelwerk-dashboard__shape--status"></span>
		</div>
		<template v-else>
			<span class="indicator" :class="block.indicator" aria-hidden="true"></span>
			<div class="stempelwerk-dashboard__text">
				<p id="stempelwerk-dashboard-headline" class="stempelwerk-dashboard__heading">{{ block.headline }}</p>
				<p v-for="line in block.lines" :key="line" class="stempelwerk-dashboard__below">{{ line }}</p>
				<p v-if="block.settings && block.settings.hint" class="stempelwerk-dashboard__below">{{ block.settings.hint }}</p>
			</div>
			<ConnectionRows v-if="several" class="stempelwerk-dashboard__connections" :store="store" :layout="layout" :can_fetch="state.can_create" />
			<div v-if="has_actions" class="stempelwerk-dashboard__actions">
				<a v-if="block.log" class="stempelwerk-dashboard__link" :href="block.log">{{ __("Fetch log") }}</a>
				<a v-if="block.settings && block.settings.href" class="btn btn-default btn-sm" :href="block.settings.href">{{ block.settings.label }}</a>
				<button
					v-if="block.can_fetch"
					type="button"
					class="btn btn-default btn-sm"
					data-action="fetch"
					:aria-disabled="block.busy ? 'true' : undefined"
					:aria-busy="block.busy ? 'true' : 'false'"
					aria-describedby="stempelwerk-dashboard-headline"
					@click="store.fetch_now()"
				>
					{{ __("Fetch now") }}
				</button>
			</div>
		</template>
	</section>
</template>

<script setup>
// The state of the import in one line, in the sentences of the import overview, with the way to the log, "Fetch now"
// or the way to the settings, each only for whoever may take it (status_block in dashboard.js). While a fetch runs its
// button stays where it is and keeps the focus, marked as disabled; the store starts no second one. With several
// connections in view the line stands for all of them and a row for each follows, before the actions.
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import ConnectionRows from "../import/components/ConnectionRows.vue";
import { selected } from "../import/connections.js";
import { status_block } from "./dashboard.js";
import { relative_time } from "../import/format.js";
import { STORE_KEY } from "./store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
// Ticks once a minute, so "12 minutes ago" moves on while the page stays open.
const minute = ref(0);
let timer = null;

const block = computed(() => {
	minute.value;
	return status_block(state, relative_time);
});
const several = computed(() => selected(state).length > 1);
const has_actions = computed(() => block.value.log || block.value.can_fetch || (block.value.settings && block.value.settings.href));

onMounted(() => {
	timer = setInterval(() => (minute.value += 1), 60000);
});
onBeforeUnmount(() => clearInterval(timer));
</script>

<style>
.stempelwerk-dashboard__status {
	display: flex;
	align-items: center;
	gap: var(--margin-md);
	min-height: 64px;
	padding: 10px var(--padding-md);
}

.stempelwerk-dashboard--mobile .stempelwerk-dashboard__status {
	flex-wrap: wrap;
}

/* Several connections: the headline, a row for each in the full width, and the actions in a line of their own. */
.stempelwerk-dashboard__status--several {
	flex-wrap: wrap;
	gap: 8px;
}

.stempelwerk-dashboard__connections {
	flex: 1 0 100%;
}

.stempelwerk-dashboard__status--several .stempelwerk-dashboard__actions {
	flex: 1 0 100%;
	justify-content: flex-end;
}

.stempelwerk-dashboard__actions {
	display: flex;
	flex: none;
	align-items: center;
	gap: var(--margin-md);
}

/* On a phone the actions are a line of their own below the text, "Fetch now" at its end. */
.stempelwerk-dashboard--mobile .stempelwerk-dashboard__actions {
	flex: 1 0 100%;
	justify-content: space-between;
}

.stempelwerk-dashboard__link {
	display: inline-flex;
	align-items: center;
	color: var(--text-color);
	font-size: var(--text-sm);
	font-weight: 600;
	text-decoration: underline;
	white-space: nowrap;
}

.stempelwerk-dashboard--mobile .stempelwerk-dashboard__link,
.stempelwerk-dashboard--tablet .stempelwerk-dashboard__link {
	min-height: 44px;
}

.stempelwerk-dashboard__shape--status {
	width: min(320px, 70%);
	height: 14px;
}
</style>
