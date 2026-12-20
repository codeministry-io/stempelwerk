<template>
	<section class="stempelwerk-dashboard__card stempelwerk-dashboard__first" aria-labelledby="stempelwerk-dashboard-first">
		<h2 id="stempelwerk-dashboard-first" class="stempelwerk-dashboard__heading stempelwerk-dashboard__first-heading" tabindex="-1">{{ __("Get started with Stempelwerk") }}</h2>
		<p class="stempelwerk-dashboard__lead">{{ __("Nothing has been imported from Kimai yet. Three steps lead to the first Timesheets.") }}</p>
		<ol class="stempelwerk-dashboard__steps">
			<li
				v-for="step in steps"
				:key="step.key"
				class="stempelwerk-dashboard__step stempelwerk-dashboard__card"
				:data-step="step.key"
				:data-state="step.state"
				:aria-current="step.state === 'current' ? 'step' : undefined"
			>
				<span class="stempelwerk-dashboard__step-mark" aria-hidden="true">
					<svg v-if="step.state === 'done'" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" focusable="false">
						<path d="M3.5 8.5 6.5 11.5 12.5 4.5" />
					</svg>
					<template v-else>{{ step.number }}</template>
				</span>
				<h3 class="stempelwerk-dashboard__heading">{{ step.title }}</h3>
				<p v-if="step.state === 'done'" class="stempelwerk-dashboard__step-text">{{ __("Done") }}</p>
				<p v-if="step.text" class="stempelwerk-dashboard__step-text">{{ step.text }}</p>
				<ul v-if="step.problems && step.problems.length" class="stempelwerk-dashboard__step-text stempelwerk-dashboard__problems">
					<li v-for="problem in step.problems" :key="problem">{{ problem }}</li>
				</ul>
				<p v-if="step.settings && step.settings.hint" class="stempelwerk-dashboard__step-text">{{ step.settings.hint }}</p>
				<p v-if="step.error" class="stempelwerk-dashboard__step-text stempelwerk-dashboard__error">
					<span class="indicator red" aria-hidden="true"></span><span>{{ step.error }}</span>
				</p>
				<a v-if="step.settings && step.settings.href" class="btn btn-primary btn-sm stempelwerk-dashboard__step-action" :href="step.settings.href">{{ step.settings.label }}</a>
				<button
					v-if="step.fetch"
					type="button"
					class="btn btn-sm stempelwerk-dashboard__step-action"
					:class="step.state === 'current' ? 'btn-primary' : 'btn-default'"
					data-action="fetch"
					:disabled="!step.fetch.enabled && !step.fetch.busy"
					:aria-disabled="step.fetch.busy ? 'true' : undefined"
					:aria-busy="step.fetch.busy ? 'true' : 'false'"
					@click="store.fetch_now()"
				>
					{{ __("Fetch now") }}
				</button>
				<a v-if="step.href" class="btn btn-default btn-sm stempelwerk-dashboard__step-action" :href="step.href">{{ __("Open import overview") }}</a>
			</li>
		</ol>
	</section>
</template>

<script setup>
// The way in while no fetch has ever run, in the place of the status and the tiles: three numbered steps, the first
// with what the settings still lack. What each says and offers to whom is decided in dashboard.js (first_steps).
import { computed, inject } from "vue";
import { first_steps } from "./dashboard.js";
import { STORE_KEY } from "./store.js";

const store = inject(STORE_KEY);
const steps = computed(() => first_steps(store.state));
</script>

<style>
.stempelwerk-dashboard__first {
	padding: var(--padding-lg);
}

.stempelwerk-dashboard__first-heading {
	font-size: var(--text-lg);
}

.stempelwerk-dashboard__lead {
	margin: 4px 0 var(--margin-md);
	color: var(--text-color);
	font-size: var(--text-base);
}

.stempelwerk-dashboard__steps {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr));
	gap: var(--margin-md);
	margin: 0;
	padding: 0;
	list-style: none;
}

.stempelwerk-dashboard--mobile .stempelwerk-dashboard__steps {
	grid-template-columns: minmax(0, 1fr);
}

.stempelwerk-dashboard__step {
	display: flex;
	flex-direction: column;
	gap: 8px;
	padding: var(--padding-md);
}

.stempelwerk-dashboard__step[data-state="current"] {
	border-color: var(--stempelwerk-dashboard-accent);
}

.stempelwerk-dashboard__step-mark {
	display: inline-grid;
	flex: none;
	place-items: center;
	width: 24px;
	height: 24px;
	border-radius: 50%;
	background: var(--subtle-fg);
	color: var(--text-color);
	font-size: var(--text-sm);
	font-weight: 600;
}

.stempelwerk-dashboard__step[data-state="done"] .stempelwerk-dashboard__step-mark {
	background: var(--bg-green);
	color: var(--text-on-green);
}

.stempelwerk-dashboard__step-text {
	margin: 0;
	color: var(--text-color);
	font-size: var(--text-sm);
	line-height: 1.5;
}

.stempelwerk-dashboard__problems {
	padding-left: 18px;
}

.stempelwerk-dashboard__error {
	display: flex;
	align-items: baseline;
	gap: 6px;
}

/* The actions of the three steps stand on one line, whatever is above them, and a long one breaks within its card:
   two classes outweigh the desk's fixed height and single line of a small button. */
.stempelwerk-dashboard .stempelwerk-dashboard__step-action {
	align-self: flex-start;
	max-width: 100%;
	height: auto;
	margin-top: auto;
	white-space: normal;
}
</style>
