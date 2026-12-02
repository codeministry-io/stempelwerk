<template>
	<div ref="root" class="stempelwerk-billing__desktop">
		<div class="stempelwerk-billing__page-head">
			<section class="stempelwerk-billing__toolbar" :aria-label="__('Period and fetch')">
				<slot name="toolbar" />
			</section>
			<!-- The batch of all ready customers starts here; the dialog is a component of its own. -->
			<div data-component="BatchDialog" class="stempelwerk-billing__batch-place"><BatchDialog part="button" :layout="layout" /></div>
		</div>
		<!-- The states of the whole page (loading, empty, not set up, error) are a region of their own. -->
		<slot name="states" />
		<template v-if="ready">
			<div class="stempelwerk-billing__kpis" role="group" :aria-label="__('Key figures')">
				<!-- A figure that sets a filter is a toggle button; the two sums are plain figures (kpi.js). -->
				<component
					:is="figure.filter ? 'button' : 'div'"
					v-for="figure in figures"
					:key="figure.key"
					:type="figure.filter ? 'button' : undefined"
					class="stempelwerk-billing__kpi"
					:aria-pressed="figure.filter ? (figure.active ? 'true' : 'false') : undefined"
					@click="figure.filter && store.set_filter(kpi_filter(state.route.filter, figure))"
				>
					<span class="stempelwerk-billing__kpi-label">{{ figure.label }}</span>
					<span class="stempelwerk-billing__kpi-value">{{ figure.value || "–" }}</span>
				</component>
			</div>

			<div class="stempelwerk-billing__workspace" :style="{ gridTemplateColumns: grid_template(widths) }">
				<nav :id="ids.customers" class="stempelwerk-billing__column stempelwerk-billing__customers" :aria-label="__('Customers')">
					<slot name="customers" />
				</nav>
				<div
					role="separator"
					class="stempelwerk-billing__splitter"
					aria-orientation="vertical"
					:aria-controls="ids.customers"
					:aria-label="__('Resize the customer list')"
					v-bind="separator('customers', widths, available)"
					tabindex="0"
					@keydown="on_key('customers', $event)"
					@pointerdown="start_drag('customers', $event)"
					@pointermove="move_drag"
					@pointerup="end_drag"
					@pointercancel="end_drag"
					@dblclick="set_width('customers', reset_width('customers'))"
				></div>
				<section :id="ids.entries" class="stempelwerk-billing__column stempelwerk-billing__detail" role="region" :aria-label="__('Entries')">
					<template v-if="state.route.customer">
						<div class="stempelwerk-billing__column-head">
							<h2 class="stempelwerk-billing__customer" tabindex="-1">{{ selection_title(state.route) }}</h2>
						</div>
						<slot name="entries" />
					</template>
					<p v-else class="stempelwerk-billing__hint">{{ __("Choose a customer from the list.") }}</p>
				</section>
				<div
					role="separator"
					class="stempelwerk-billing__splitter"
					aria-orientation="vertical"
					:aria-controls="ids.preview"
					:aria-label="__('Resize the preview')"
					v-bind="separator('preview', widths, available)"
					tabindex="0"
					@keydown="on_key('preview', $event)"
					@pointerdown="start_drag('preview', $event)"
					@pointermove="move_drag"
					@pointerup="end_drag"
					@pointercancel="end_drag"
					@dblclick="set_width('preview', reset_width('preview'))"
				></div>
				<aside :id="ids.preview" class="stempelwerk-billing__column stempelwerk-billing__preview" :aria-label="__('Preview')">
					<slot name="options" />
					<p v-if="is_unassigned(state.route)" class="stempelwerk-billing__hint">{{ __("Entries without a customer have no invoice. Map them first.") }}</p>
					<template v-else-if="state.route.customer">
						<slot name="preview" />
						<slot name="summary" />
					</template>
				</aside>
			</div>
		</template>
	</div>
</template>

<script setup>
// From 1200 pixels: three columns in one card with splitters between them, the key figures above them as filters
// (design.md, "Desktop (1440)"). The widths a person sets are kept in the User Settings of the desk through
// settings.js, saved once after the last move; splitter.js decides the limits, the keys, the drag and how a saved
// width fits the screen it is shown on. The key figures are the server's totals (kpi.js).
import { computed, inject, onBeforeUnmount, onMounted, ref } from "vue";
import { desk_numbers } from "../format.js";
import { kpi_figures, kpi_filter } from "../kpi.js";
import { watch_width } from "../layout.js";
import { create_settings } from "../settings.js";
import {
	SAVE_DELAY,
	debounce,
	drag_width,
	fit_widths,
	grid_template,
	key_width,
	reset_width,
	separator,
	with_width,
} from "../splitter.js";
import BatchDialog from "../components/BatchDialog.vue";
import { selection_title } from "../customer_list.js";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";

defineProps({
	layout: { type: String, default: null },
	ready: { type: Boolean, default: false },
});

const store = inject(STORE_KEY);
const state = store.state;
const root = ref(null);
const numbers = desk_numbers();
const ids = {
	customers: "stempelwerk-billing-column-customers",
	entries: "stempelwerk-billing-column-entries",
	preview: "stempelwerk-billing-column-preview",
};

// The widths the person chose (or saved before), and the width of the card they share; what is shown is the choice
// fitted to the card, so a screen that grows again gets the chosen widths back.
const preferred = ref(null);
const available = ref(null);
const widths = computed(() => fit_widths(preferred.value, available.value));
const figures = computed(() => kpi_figures(state.overview, state.route.filter, numbers));

// The User Settings of the desk; the store reads rounding and grouping from the same key, and the desk's own cache
// of it means this second load costs no second request once the store has read it.
const settings = create_settings(globalThis.frappe || {});
const saver = debounce((chosen) => settings.save_widths(chosen), SAVE_DELAY);

function set_width(name, width) {
	preferred.value = with_width(widths.value, name, width);
	saver.call(preferred.value);
}

function on_key(name, event) {
	const width = key_width(name, widths.value, event.key, available.value);
	if (width === null) return;
	event.preventDefault();
	set_width(name, width);
}

let drag = null;

function start_drag(name, event) {
	if (event.button !== 0) return;
	event.preventDefault();
	drag = { name, x: event.clientX, start: widths.value[name] };
	event.currentTarget.setPointerCapture(event.pointerId);
	event.currentTarget.focus();
}

function move_drag(event) {
	if (!drag) return;
	set_width(drag.name, drag_width(drag.name, drag.start, event.clientX - drag.x, widths.value, available.value));
}

function end_drag() {
	if (!drag) return;
	drag = null;
	saver.flush();
}

let stop_watching = () => {};

onMounted(async () => {
	// The card's border takes one pixel on each side of the columns.
	stop_watching = watch_width(root.value, (width) => (available.value = width - 2));
	const saved = await settings.load();
	if (saved.widths && preferred.value === null) preferred.value = saved.widths;
});

onBeforeUnmount(() => {
	stop_watching();
	saver.flush();
});
</script>

<style>
.stempelwerk-billing__desktop {
	display: grid;
	gap: 12px;
	min-width: 0;
}

.stempelwerk-billing__kpis {
	display: grid;
	grid-template-columns: repeat(6, minmax(0, 1fr));
	gap: 8px;
}

.stempelwerk-billing__kpi {
	display: grid;
	align-content: center;
	gap: 2px;
	min-height: 56px;
	padding: 8px 12px;
	text-align: left;
	color: var(--text-color);
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
	transition: border-color var(--stempelwerk-billing-duration-short) var(--stempelwerk-billing-ease);
}

.stempelwerk-billing__kpi[aria-pressed="true"] {
	border-color: var(--primary);
	box-shadow: inset 0 0 0 1px var(--primary);
}

.stempelwerk-billing__kpi-label {
	font-size: var(--text-sm);
	color: var(--text-muted);
}

.stempelwerk-billing__kpi-value {
	font-size: var(--text-lg);
	font-weight: 600;
	font-variant-numeric: tabular-nums;
}

/* The card holds the three columns; each scrolls on its own, the card is as high as the window leaves room for. */
.stempelwerk-billing__desktop .stempelwerk-billing__workspace {
	gap: 0;
	height: max(640px, calc(100vh - 240px));
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	overflow: hidden;
}

.stempelwerk-billing__desktop .stempelwerk-billing__column {
	padding: 0 12px 12px;
	overflow-y: auto;
	overscroll-behavior: contain;
}

.stempelwerk-billing__desktop .stempelwerk-billing__preview {
	padding-bottom: 0;
}

.stempelwerk-billing__column-head {
	position: sticky;
	top: 0;
	z-index: 1;
	padding-top: 12px;
	background: var(--card-bg);
}

.stempelwerk-billing__desktop .stempelwerk-billing__customers,
.stempelwerk-billing__desktop .stempelwerk-billing__preview {
	padding-top: 12px;
}

/* A line of one pixel with a target of 24 pixels around it (design.md: targets at least 24 × 24). */
.stempelwerk-billing__splitter {
	position: relative;
	z-index: 2;
	background: var(--border-color);
	cursor: col-resize;
	touch-action: none;
}

.stempelwerk-billing__splitter::before {
	position: absolute;
	inset: 0 -12px;
	content: "";
}

.stempelwerk-billing__splitter:hover,
.stempelwerk-billing__splitter:focus-visible {
	background: var(--primary);
}
</style>
