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

		<section class="stempelwerk-billing__toolbar" :aria-label="__('Period and fetch')">
			<PeriodPicker :layout="layout" />
			<FetchStatus :layout="layout" />
		</section>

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

		<template v-else>
			<!-- A failure after data was shown: the data stays, the failure is said above it. -->
			<div v-if="state.error" class="alert alert-danger stempelwerk-billing__inline-error" role="alert">
				<span>{{ state.error }}</span>
				<button type="button" class="btn btn-default btn-xs" @click="retry">{{ __("Try again") }}</button>
			</div>

			<div class="stempelwerk-billing__workspace">
				<!-- Level 1 below 768 pixels, the left column from 768. -->
				<nav
					v-if="layout !== 'mobile' || !state.route.customer"
					class="stempelwerk-billing__column stempelwerk-billing__customers"
					:aria-label="__('Customers')"
				>
					<CustomerList :layout="layout" />
				</nav>

				<section
					v-if="layout !== 'mobile' || state.route.customer"
					class="stempelwerk-billing__column stempelwerk-billing__detail"
					:class="{ 'stempelwerk-billing__level': layout === 'mobile' }"
					:aria-label="state.route.customer || __('Entries')"
				>
					<template v-if="state.route.customer">
						<div class="stempelwerk-billing__detail-head">
							<button
								v-if="layout === 'mobile'"
								type="button"
								class="btn btn-default btn-sm"
								@click="store.select_customer(null)"
							>
								{{ __("Back to the customers") }}
							</button>
							<h2 ref="heading" class="stempelwerk-billing__customer" tabindex="-1">{{ state.route.customer }}</h2>
						</div>
						<div class="stempelwerk-billing__placeholder" data-component="OptionsBar">
							{{ __("The rounding and grouping options follow in a later step.") }}
						</div>
						<div
							v-if="layout !== 'desktop'"
							class="stempelwerk-billing__tabs"
							role="tablist"
							:aria-label="__('Entries and preview')"
							@keydown="on_tab_key"
						>
							<button
								v-for="tab in tabs"
								:id="`stempelwerk-billing-tab-${tab.name}`"
								:key="tab.name"
								type="button"
								role="tab"
								class="btn btn-sm"
								:class="state.route.tab === tab.name ? 'btn-primary' : 'btn-default'"
								:aria-selected="state.route.tab === tab.name ? 'true' : 'false'"
								aria-controls="stempelwerk-billing-tabpanel"
								:tabindex="state.route.tab === tab.name ? 0 : -1"
								@click="store.switch_tab(tab.name)"
							>
								{{ tab.label }}
							</button>
						</div>
						<div
							id="stempelwerk-billing-tabpanel"
							:role="layout !== 'desktop' ? 'tabpanel' : undefined"
							:aria-labelledby="layout !== 'desktop' ? `stempelwerk-billing-tab-${state.route.tab}` : undefined"
						>
							<div
								v-if="layout === 'desktop' || state.route.tab === 'entries'"
								class="stempelwerk-billing__placeholder"
								data-component="EntryList"
							>
								{{ __("The entries follow in a later step.") }}
							</div>
							<div v-else class="stempelwerk-billing__placeholder" data-component="InvoicePreview">
								{{ __("The invoice preview follows in a later step.") }}
							</div>
						</div>
						<div
							v-if="layout !== 'desktop'"
							class="stempelwerk-billing__placeholder stempelwerk-billing__summary"
							data-component="SummaryBar"
						>
							{{ __("The summary bar follows in a later step.") }}
						</div>
					</template>
					<p v-else class="stempelwerk-billing__hint">{{ __("Choose a customer from the list.") }}</p>
				</section>

				<aside
					v-if="layout === 'desktop'"
					class="stempelwerk-billing__column stempelwerk-billing__preview"
					:aria-label="__('Preview')"
				>
					<div v-if="state.route.customer" class="stempelwerk-billing__placeholder" data-component="InvoicePreview">
						{{ __("The invoice preview follows in a later step.") }}
					</div>
				</aside>
			</div>
		</template>
	</div>
</template>

<script setup>
// The shell of the billing page: its landmarks, the states of the whole page and the places of the components
// of later steps, each marked with data-component and shown as an honest placeholder until it is built. The
// layout class on the root follows the width of the page's element (layout.js), not that of the window.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import CustomerList from "./components/CustomerList.vue";
import FetchStatus from "./components/FetchStatus.vue";
import PeriodPicker from "./components/PeriodPicker.vue";
import { layout_class, layout_for, watch_width } from "./layout.js";
import { motion_properties, watch_reduced_motion } from "./motion.js";
import { STORE_KEY } from "./store.js";

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const heading = ref(null);
const layout = ref(null);
// Whether the person asked the system for reduced motion; the root then carries zero durations for every
// component (motion.js).
const reduced = ref(false);
let stop_watching = () => {};
let stop_watching_motion = () => {};

const tabs = [
	{ name: "entries", label: __("Entries") },
	{ name: "preview", label: __("Preview") },
];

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

// Arrow keys move between the two tabs (the roving tabindex of a tablist), Home and End go to the first and last.
function on_tab_key(event) {
	const order = tabs.map((tab) => tab.name);
	const index = order.indexOf(state.route.tab);
	const target = {
		ArrowRight: order[(index + 1) % order.length],
		ArrowLeft: order[(index + order.length - 1) % order.length],
		Home: order[0],
		End: order[order.length - 1],
	}[event.key];
	if (!target) return;
	event.preventDefault();
	store.switch_tab(target).then(() => {
		const button = root.value && root.value.querySelector(`#stempelwerk-billing-tab-${target}`);
		if (button) button.focus();
	});
}

// Below 768 pixels the customer opens as a level of its own, with the focus on its name (design.md, "Fokus").
watch(
	() => state.route.customer,
	async (customer) => {
		if (!customer || layout.value !== "mobile") return;
		await nextTick();
		if (heading.value) heading.value.focus();
	}
);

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
	scroll-padding-bottom: 72px;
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

.stempelwerk-billing__placeholder {
	padding: 12px;
	border: 1px dashed var(--border-color);
	border-radius: var(--border-radius);
	color: var(--text-muted);
	font-size: var(--text-sm);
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
.stempelwerk-billing__detail-head,
.stempelwerk-billing__tabs,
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
	grid-template-columns: 1fr;
	gap: 12px;
}

.stempelwerk-billing__column {
	display: grid;
	align-content: start;
	gap: 12px;
	min-width: 0;
}

.stempelwerk-billing__summary {
	position: sticky;
	bottom: 0;
	background: var(--fg-color);
}

.stempelwerk-billing--mobile .stempelwerk-billing__summary {
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
}

.stempelwerk-billing--mobile .btn,
.stempelwerk-billing--tablet .btn {
	min-height: 44px;
}

.stempelwerk-billing--mobile .stempelwerk-billing__level {
	animation: stempelwerk-billing-level var(--stempelwerk-billing-duration-long) var(--stempelwerk-billing-ease);
}

.stempelwerk-billing--tablet .stempelwerk-billing__workspace {
	grid-template-columns: 264px minmax(0, 1fr);
}

.stempelwerk-billing--desktop .stempelwerk-billing__workspace {
	grid-template-columns: 304px minmax(520px, 1fr) 400px;
	gap: 0;
	min-height: 640px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-billing--desktop .stempelwerk-billing__column {
	padding: 12px;
	overflow-y: auto;
}

.stempelwerk-billing--desktop .stempelwerk-billing__column + .stempelwerk-billing__column {
	border-left: 1px solid var(--border-color);
}

@keyframes stempelwerk-billing-appear {
	to {
		opacity: 1;
	}
}

@keyframes stempelwerk-billing-level {
	from {
		opacity: 0;
		transform: translateX(24px);
	}
}

@media (prefers-reduced-motion: reduce) {
	.stempelwerk-billing--mobile .stempelwerk-billing__level {
		animation: none;
	}
}
</style>
