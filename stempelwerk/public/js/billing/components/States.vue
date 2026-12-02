<template>
	<div class="stempelwerk-billing__states" :data-state="view.kind">
		<div
			v-if="view.kind === 'loading'"
			class="stempelwerk-billing__state-skeletons"
			role="status"
			:aria-label="view.heading"
		>
			<div v-for="row in 6" :key="row" class="stempelwerk-billing__state-skeleton" aria-hidden="true"></div>
		</div>

		<section
			v-else-if="view.replaces"
			class="stempelwerk-billing__state"
			:role="view.kind === 'error' ? 'alert' : undefined"
			:aria-labelledby="heading_id"
		>
			<h2 :id="heading_id" class="stempelwerk-billing__state-title" tabindex="-1">{{ view.heading }}</h2>
			<p class="stempelwerk-billing__state-text">{{ view.text }}</p>
			<ul v-if="view.problems.length" class="stempelwerk-billing__state-problems">
				<li v-for="problem in view.problems" :key="problem.code">{{ problem.text }}</li>
			</ul>
			<p v-if="view.hint" class="stempelwerk-billing__state-hint">{{ view.hint }}</p>
			<div v-if="view.action || view.secondary" class="stempelwerk-billing__state-actions">
				<a v-if="view.action && view.action.href" class="btn btn-primary btn-sm" :href="view.action.href">{{ view.action.label }}</a>
				<button
					v-else-if="view.action"
					type="button"
					class="btn btn-primary btn-sm"
					:disabled="view.action.disabled || undefined"
					@click="run(view.action)"
				>{{ view.action.label }}</button>
				<button v-if="view.secondary" type="button" class="btn btn-default btn-sm" @click="run(view.secondary)">{{ view.secondary.label }}</button>
			</div>
		</section>

		<!-- Notices above data the page can still show: a failure after data was shown, a setup not ready yet. -->
		<section
			v-for="(notice, index) in view.notices"
			:key="notice.kind"
			class="stempelwerk-billing__state stempelwerk-billing__state--notice"
			:role="notice.kind === 'stale' ? 'alert' : undefined"
			:aria-labelledby="`${heading_id}-${index}`"
		>
			<h2 :id="`${heading_id}-${index}`" class="stempelwerk-billing__state-title">{{ notice.heading }}</h2>
			<p class="stempelwerk-billing__state-text">{{ notice.text }}</p>
			<ul v-if="notice.problems.length" class="stempelwerk-billing__state-problems">
				<li v-for="problem in notice.problems" :key="problem.code">{{ problem.text }}</li>
			</ul>
			<p v-if="notice.hint" class="stempelwerk-billing__state-hint">{{ notice.hint }}</p>
			<div v-if="notice.action" class="stempelwerk-billing__state-actions">
				<a v-if="notice.action.href" class="btn btn-default btn-sm" :href="notice.action.href">{{ notice.action.label }}</a>
				<button v-else type="button" class="btn btn-default btn-sm" @click="run(notice.action)">{{ notice.action.label }}</button>
			</div>
		</section>
	</div>
</template>

<script setup>
// The states of the whole page: loading, no access, not set up, error, empty, and the notices above the data.
// Which one shows, its texts and its actions are decided in states.js; this only binds them and announces each
// new state through the page's one live region (store.announce). It works in any container at any width: the
// shell places it below the toolbar and hides the workspace while the state replaces it (states.js,
// replaces_workspace). A notice's action is never primary, so the page's own primary action stays the only one.
import { computed, inject, watch } from "vue";
import { page_state } from "../states.js";
import { STORE_KEY } from "../store.js";

const store = inject(STORE_KEY);
const state = store.state;
const heading_id = "stempelwerk-billing-state";

// The period as the picker names it: a month in the desk's language, a range in the user's date format.
const period_label = computed(() => {
	const period = state.route.period;
	if (!period) return "";
	if (period.month) return globalThis.moment ? globalThis.moment(period.month, "YYYY-MM").format("MMMM YYYY") : period.month;
	const datetime = globalThis.frappe && globalThis.frappe.datetime;
	const user = (day) => (datetime && datetime.str_to_user ? datetime.str_to_user(day) : day);
	return __("{0} to {1}", [user(period.first), user(period.last)]);
});

const view = computed(() => page_state(state, period_label.value));

watch(
	() => view.value.announcement,
	(text) => {
		if (text) store.announce(text);
	},
	{ immediate: true }
);

function run(action) {
	if (action.kind === "retry") store.refresh();
	else if (action.kind === "fetch") store.fetch_now();
	else if (action.kind === "previous_period") store.shift_period(-1);
}
</script>

<style scoped>
.stempelwerk-billing__states {
	display: grid;
	gap: 12px;
	min-width: 0;
}

.stempelwerk-billing__states:empty {
	display: none;
}

.stempelwerk-billing__state {
	padding: 24px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	color: var(--text-color);
	overflow-wrap: anywhere;
}

.stempelwerk-billing__state--notice {
	padding: 12px 16px;
}

.stempelwerk-billing__state-title {
	margin: 0 0 8px;
	font-size: var(--text-lg);
	color: var(--text-color);
}

.stempelwerk-billing__state--notice .stempelwerk-billing__state-title {
	font-size: var(--text-base);
}

.stempelwerk-billing__state-text,
.stempelwerk-billing__state-hint {
	margin: 0 0 8px;
	font-size: var(--text-base);
}

.stempelwerk-billing__state-hint {
	color: var(--text-muted);
}

.stempelwerk-billing__state-problems {
	margin: 0 0 12px;
	padding-left: 20px;
}

.stempelwerk-billing__state-actions {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
}

/* Targets of at least 24 × 24 pixels (WCAG 2.2, target size minimum). */
.stempelwerk-billing__state-actions .btn {
	min-height: 24px;
}

.stempelwerk-billing__state-skeletons {
	display: grid;
	gap: 8px;
}

/* Rows in the height of a real row, shown only after 300 ms so a quick answer never flashes them; no shimmer. */
.stempelwerk-billing__state-skeleton {
	height: 56px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-billing-state-appear 1ms linear 300ms forwards;
}

@keyframes stempelwerk-billing-state-appear {
	to {
		opacity: 1;
	}
}
</style>
