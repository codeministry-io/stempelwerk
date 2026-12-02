<template>
	<div
		ref="root"
		class="stempelwerk-billing"
		:class="layout_class(layout)"
		:data-layout="layout || undefined"
		:aria-busy="state.loading ? 'true' : 'false'"
		:style="motion_properties(reduced)"
	>
		<!-- One polite live region for the whole page: the fetch, the sums and the batch announce through it. -->
		<p class="stempelwerk-billing__announcer" role="status" aria-live="polite" aria-atomic="true">
			{{ state.announcement }}
		</p>

		<!-- Every layout gets the same regions; only where it puts them differs (layouts/). -->
		<component :is="arrangement" v-if="arrangement" :layout="layout" :ready="state.status === 'ready'">
			<template #toolbar>
				<PeriodPicker :layout="layout" />
				<FetchStatus :layout="layout" />
			</template>

			<template #states>
				<!-- The states of the whole page; a component of their own (States) takes this place. -->
				<div data-component="States" class="stempelwerk-billing__states">
					<div
						v-if="state.status === 'loading'"
						class="stempelwerk-billing__skeleton"
						role="status"
						:aria-label="__('Loading the billing page…')"
					>
						<div v-for="row in 6" :key="row" class="stempelwerk-billing__skeleton-row" aria-hidden="true"></div>
					</div>

					<div v-else-if="state.status === 'error'" class="stempelwerk-billing__notice" role="alert">
						<h2 class="stempelwerk-billing__notice-title">{{ __("The billing page could not be loaded.") }}</h2>
						<p>{{ state.error }}</p>
						<button type="button" class="btn btn-default btn-sm" @click="retry">{{ __("Try again") }}</button>
					</div>

					<div v-else-if="state.status === 'not_set_up'" class="stempelwerk-billing__notice">
						<h2 class="stempelwerk-billing__notice-title">{{ __("Nothing has been fetched from Kimai yet.") }}</h2>
						<p>{{ __("Check the Stempelwerk Settings, then fetch the time entries from Kimai.") }}</p>
						<div class="stempelwerk-billing__actions">
							<button type="button" class="btn btn-default btn-sm" @click="open_settings">
								{{ __("Open the Stempelwerk Settings") }}
							</button>
							<button type="button" class="btn btn-primary btn-sm" :disabled="state.fetching" @click="store.fetch_now()">
								{{ __("Fetch now") }}
							</button>
						</div>
					</div>

					<div v-else-if="state.status === 'empty'" class="stempelwerk-billing__notice">
						<h2 class="stempelwerk-billing__notice-title">{{ __("No open hours for {0}", [period_label]) }}</h2>
						<div class="stempelwerk-billing__actions">
							<button type="button" class="btn btn-primary btn-sm" :disabled="state.fetching" @click="store.fetch_now()">
								{{ __("Fetch now") }}
							</button>
							<button type="button" class="btn btn-default btn-sm" @click="store.shift_period(-1)">
								{{ __("Previous period") }}
							</button>
						</div>
					</div>

					<!-- A failure after data was shown: the data stays, the failure is said above it. -->
					<div v-else-if="state.error" class="alert alert-danger stempelwerk-billing__inline-error" role="alert">
						<span>{{ state.error }}</span>
						<button type="button" class="btn btn-default btn-xs" @click="retry">{{ __("Try again") }}</button>
					</div>
				</div>
			</template>

			<template #customers><CustomerList :layout="layout" /></template>
			<template #options><OptionsBar :layout="layout" /></template>
			<template #entries><EntryList :layout="layout" /></template>
			<template #preview><InvoicePreview :layout="layout" /></template>
			<template #summary><SummaryBar :layout="layout" /></template>
		</component>
	</div>
</template>

<script setup>
// The shell of the billing page: its live region, the states of the whole page and the regions every layout gets.
// Which layout arranges them follows the width of the page's element (layout.js), not that of the window; the
// layouts under layouts/ decide where each region sits and implement none of them.
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import CustomerList from "./components/CustomerList.vue";
import EntryList from "./components/EntryList.vue";
import FetchStatus from "./components/FetchStatus.vue";
import InvoicePreview from "./components/InvoicePreview.vue";
import OptionsBar from "./components/OptionsBar.vue";
import PeriodPicker from "./components/PeriodPicker.vue";
import SummaryBar from "./components/SummaryBar.vue";
import { layout_class, layout_for, layout_traits, watch_width } from "./layout.js";
import DesktopLayout from "./layouts/DesktopLayout.vue";
import MobileLayout from "./layouts/MobileLayout.vue";
import TabletLayout from "./layouts/TabletLayout.vue";
import { motion_properties, watch_reduced_motion } from "./motion.js";
import { STORE_KEY } from "./store.js";

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const layout = ref(null);
// Whether the person asked the system for reduced motion; the root then carries zero durations for every
// component (motion.js).
const reduced = ref(false);
let stop_watching = () => {};
let stop_watching_motion = () => {};

const ARRANGEMENTS = { mobile: MobileLayout, tablet: TabletLayout, desktop: DesktopLayout };
// Nothing is arranged before the width is measured, so a phone never flashes the three columns.
const arrangement = computed(() => (layout_traits(layout.value) ? ARRANGEMENTS[layout.value] : null));

// The period as a person reads it: the month by name in the desk's language, a range in the user's date format.
const period_label = computed(() => {
	const period = state.route.period;
	if (!period) return "";
	if (period.month) return window.moment ? window.moment(period.month, "YYYY-MM").format("MMMM YYYY") : period.month;
	const user = (day) => (window.frappe && frappe.datetime ? frappe.datetime.str_to_user(day) : day);
	return __("{0} to {1}", [user(period.first), user(period.last)]);
});

function retry() {
	// Without a period there is nothing to ask the server again; only a reload reads the site's date anew.
	if (state.route.period) store.refresh();
	else window.location.reload();
}

function open_settings() {
	frappe.set_route("Form", "Stempelwerk Settings");
}

onMounted(() => {
	const element = root.value.parentElement || root.value;
	stop_watching = watch_width(element, (width) => {
		const next = layout_for(width);
		if (next) layout.value = next;
	});
	stop_watching_motion = watch_reduced_motion((value) => (reduced.value = value));
});

onBeforeUnmount(() => {
	stop_watching();
	stop_watching_motion();
});
</script>

<style>
/* Only the desk's custom properties and classes: light and dark follow the desk's theme. */
/* The easing and the durations come from motion.js as custom properties set on this element. */
.stempelwerk-billing {
	color: var(--text-color);
	font-size: var(--text-base);
	font-variant-numeric: tabular-nums;
	min-width: 0;
}

.stempelwerk-billing :focus-visible {
	outline: 2px solid var(--primary);
	outline-offset: 2px;
}

.stempelwerk-billing__announcer {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden;
	clip: rect(0 0 0 0);
	white-space: nowrap;
}

.stempelwerk-billing__toolbar {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
	margin-bottom: 12px;
}

.stempelwerk-billing__states:empty {
	display: none;
}

.stempelwerk-billing__skeleton {
	display: grid;
	gap: 8px;
}

/* The skeleton shows only after 300 ms, so a quick answer never flashes it; it does not shimmer. */
.stempelwerk-billing__skeleton-row {
	height: 56px;
	border-radius: var(--border-radius);
	background: var(--subtle-fg);
	opacity: 0;
	animation: stempelwerk-billing-appear 1ms linear 300ms forwards;
}

.stempelwerk-billing__notice {
	padding: 24px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-billing__notice-title,
.stempelwerk-billing__customer {
	margin: 0 0 8px;
	font-size: var(--text-lg);
	color: var(--text-color);
}

.stempelwerk-billing__actions,
.stempelwerk-billing__inline-error {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.stempelwerk-billing__hint {
	color: var(--text-muted);
}

.stempelwerk-billing__workspace {
	display: grid;
	grid-template-columns: minmax(0, 1fr);
	gap: 12px;
}

.stempelwerk-billing__column {
	display: grid;
	align-content: start;
	gap: 12px;
	min-width: 0;
}

/* Touch targets of at least 44 pixels below the three columns (design.md, "Fokus und Touch"). */
.stempelwerk-billing--mobile .btn,
.stempelwerk-billing--tablet .btn {
	min-height: 44px;
}

@keyframes stempelwerk-billing-appear {
	to {
		opacity: 1;
	}
}
</style>
