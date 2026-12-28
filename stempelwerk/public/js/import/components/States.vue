<template>
	<div class="stempelwerk-import__states" :data-state="view.kind">
		<section
			v-if="view.replaces"
			class="stempelwerk-import__state"
			:role="view.kind === 'error' ? 'alert' : undefined"
			:aria-labelledby="heading_id"
		>
			<h2 :id="heading_id" class="stempelwerk-import__state-title" tabindex="-1">{{ view.heading }}</h2>
			<p class="stempelwerk-import__state-text">{{ view.text }}</p>
			<ul v-if="view.problems.length" class="stempelwerk-import__state-problems">
				<li v-for="problem in view.problems" :key="problem.text">{{ problem.text }}</li>
			</ul>
			<p v-if="view.hint" class="stempelwerk-import__state-hint">{{ view.hint }}</p>
			<div v-if="view.action || view.secondary" class="stempelwerk-import__state-actions">
				<a v-if="view.action && view.action.href" class="btn btn-primary btn-sm" :href="view.action.href">{{ view.action.label }}</a>
				<button v-else-if="view.action" type="button" class="btn btn-primary btn-sm" :disabled="view.action.disabled || undefined" @click="run(view.action)">{{ view.action.label }}</button>
				<button v-if="view.secondary" type="button" class="btn btn-default btn-sm" @click="run(view.secondary)">{{ view.secondary.label }}</button>
			</div>
		</section>

		<!-- Notices above data the page can still show: a failure after data was shown, an import not set up. -->
		<section
			v-for="(notice, index) in view.notices"
			:key="notice.kind"
			class="stempelwerk-import__state stempelwerk-import__state--notice"
			:role="notice.kind === 'stale' ? 'alert' : undefined"
			:aria-labelledby="`${heading_id}-${index}`"
		>
			<h2 :id="`${heading_id}-${index}`" class="stempelwerk-import__state-title">{{ notice.heading }}</h2>
			<p class="stempelwerk-import__state-text">{{ notice.text }}</p>
			<ul v-if="notice.problems.length" class="stempelwerk-import__state-problems">
				<li v-for="problem in notice.problems" :key="problem.text">{{ problem.text }}</li>
			</ul>
			<p v-if="notice.hint" class="stempelwerk-import__state-hint">{{ notice.hint }}</p>
			<div v-if="notice.action" class="stempelwerk-import__state-actions">
				<a v-if="notice.action.href" class="btn btn-default btn-sm" :href="notice.action.href">{{ notice.action.label }}</a>
				<button v-else type="button" class="btn btn-default btn-sm" @click="run(notice.action)">{{ notice.action.label }}</button>
			</div>
		</section>
	</div>
</template>

<script setup>
// The states of the whole page: no access, not set up, empty, error, and the notices above the data. Which one
// shows, its texts and its actions are decided in states.js; this only binds them and announces each new state
// through the page's one live region (store.announce). While the page loads, its regions show their own
// skeletons, so this shows nothing then. It works in any container at any width: the layout places it below the
// totals and leaves the list out while a state replaces it. A notice's action is never primary.
import { computed, inject, watch } from "vue";
import { time_text } from "../format.js";
import { desk_names, period_label } from "../period_picker.js";
import { next_announcement, page_state } from "../states.js";
import { STORE_KEY } from "../store.js";

const store = inject(STORE_KEY);
const state = store.state;
const heading_id = "stempelwerk-import-state";

const view = computed(() =>
	page_state(state, {
		period_label: period_label(state.route.period, desk_names()),
		as_of: time_text(state.loaded_at),
	})
);

watch(
	() => view.value.announcement,
	(text, before) => {
		const next = next_announcement(state.announcement, before, text);
		if (next !== null) store.announce(next);
	},
	{ immediate: true }
);

function run(action) {
	if (action.kind === "retry") store.refresh();
	else if (action.kind === "fetch") store.fetch_now();
	else if (action.kind === "all_companies") store.set_company(null);
	else if (action.kind === "previous_period") store.shift_period(-1);
}
</script>

<style>
.stempelwerk-import__states {
	display: grid;
	gap: 12px;
	min-width: 0;
}

.stempelwerk-import__states:empty {
	display: none;
}

.stempelwerk-import__state {
	padding: 24px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	color: var(--text-color);
	overflow-wrap: anywhere;
}

.stempelwerk-import__state--notice {
	padding: 12px 16px;
}

.stempelwerk-import__state-title {
	margin: 0 0 8px;
	font-size: var(--text-lg);
	color: var(--text-color);
}

.stempelwerk-import__state--notice .stempelwerk-import__state-title {
	font-size: var(--text-base);
}

.stempelwerk-import__state-text,
.stempelwerk-import__state-hint {
	margin: 0 0 8px;
	font-size: var(--text-base);
}

.stempelwerk-import__state-hint {
	color: var(--text-muted);
}

.stempelwerk-import__state-problems {
	margin: 0 0 12px;
	padding-left: 20px;
}

.stempelwerk-import__state-actions {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
}
</style>
