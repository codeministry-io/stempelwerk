<template>
	<article v-if="!unassigned" class="stempelwerk-billing__invoice" :aria-labelledby="`${id}-title`" :aria-busy="!state.preview ? 'true' : 'false'">
		<header class="stempelwerk-billing__invoice-head">
			<h3 :id="`${id}-title`" class="stempelwerk-billing__invoice-title">{{ __("Preview") }}</h3>
			<span>{{ state.route.customer }}</span>
			<span class="stempelwerk-billing__invoice-period">{{ period }}</span>
		</header>

		<div v-if="state.customer_error && !state.preview" class="stempelwerk-billing__inline-error" role="alert">
			<span>{{ state.customer_error }}</span>
			<button type="button" class="btn btn-default btn-xs" @click="store.load_preview()">{{ __("Try again") }}</button>
		</div>

		<div v-else-if="!state.preview" class="stempelwerk-billing__entry-skeletons" role="status" :aria-label="__('Loading the preview…')">
			<div v-for="index in 3" :key="index" class="stempelwerk-billing__entry-skeleton" aria-hidden="true"></div>
		</div>

		<p v-else-if="view.empty" class="stempelwerk-billing__hint">{{ __("No line would be on the invoice.") }}</p>

		<table v-else class="stempelwerk-billing__invoice-table">
			<thead>
				<tr>
					<th scope="col">{{ __("Position") }}</th>
					<th scope="col" class="stempelwerk-billing__number">{{ __("Quantity") }}</th>
					<th scope="col" class="stempelwerk-billing__number">{{ __("Rate") }}</th>
					<th scope="col" class="stempelwerk-billing__number">{{ __("Amount") }}</th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="row in view.rows" :key="row.key">
					<th scope="row">
						<span v-if="row.date" class="stempelwerk-billing__invoice-date">{{ row.date }}</span>
						{{ row.label }}
					</th>
					<td class="stempelwerk-billing__number">{{ row.quantity }}</td>
					<td class="stempelwerk-billing__number">{{ row.rate }}</td>
					<td class="stempelwerk-billing__number">{{ row.amount }}</td>
				</tr>
			</tbody>
			<tfoot>
				<tr>
					<th scope="row" colspan="3">{{ __("Net total") }}</th>
					<td class="stempelwerk-billing__number stempelwerk-billing__invoice-total">{{ view.total }}</td>
				</tr>
			</tfoot>
		</table>

		<footer v-if="state.preview" class="stempelwerk-billing__invoice-foot">
			<p v-if="view.rounding">{{ view.rounding }}</p>
			<p v-if="view.report">{{ view.report }}</p>
			<p v-if="view.stale">{{ view.stale }}</p>
			<p>{{ __("Rates from ERPNext") }}</p>
		</footer>
	</article>
</template>

<script setup>
// The invoice as the draft would get it, as a paper-like block: position, quantity in hours, rate and amount per
// line, the net total, the rounding difference and the note on the activity report (invoice_preview.js). The
// preview is the server's; the page asks for it when it is not there and never computes a line itself.
import { computed, inject, onMounted, watch } from "vue";
import { currency_numbers } from "../format.js";
import { preview_view } from "../invoice_preview.js";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
// The entries without a customer have no invoice to preview.
const unassigned = computed(() => is_unassigned(state.route));
const id = "stempelwerk-billing-invoice";
// The amounts in the currency the preview names.
const view = computed(() => preview_view(state.preview, currency_numbers(state.preview && state.preview.currency)));
const period = computed(() => {
	const value = state.route.period || {};
	return value.month || [value.first, value.last].filter(Boolean).join(" – ");
});

function ensure() {
	if (state.route.customer && !state.preview && !state.customer_error) store.load_preview();
}
onMounted(ensure);
watch(() => [state.route.customer, Boolean(state.preview)], ensure);
</script>

<style>
.stempelwerk-billing__invoice {
	display: grid;
	gap: 12px;
	padding: 16px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
}

.stempelwerk-billing__invoice-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 12px;
	padding-bottom: 8px;
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-billing__invoice-title {
	margin: 0;
	font-size: var(--text-lg);
}

.stempelwerk-billing__invoice-period,
.stempelwerk-billing__invoice-date,
.stempelwerk-billing__invoice-foot {
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__invoice-table {
	width: 100%;
	border-collapse: collapse;
	font-variant-numeric: tabular-nums;
}

.stempelwerk-billing__invoice-table th,
.stempelwerk-billing__invoice-table td {
	padding: 4px 8px 4px 0;
	vertical-align: top;
	font-weight: normal;
	text-align: left;
}

.stempelwerk-billing__invoice-table thead th {
	color: var(--text-muted);
	font-size: var(--text-sm);
	border-bottom: 1px solid var(--border-color);
}

.stempelwerk-billing__invoice-table tfoot th,
.stempelwerk-billing__invoice-table tfoot td {
	padding-top: 8px;
	border-top: 1px solid var(--border-color);
	font-weight: 600;
}

.stempelwerk-billing__invoice-table .stempelwerk-billing__number {
	text-align: right;
	white-space: nowrap;
}

.stempelwerk-billing__invoice-total {
	font-size: var(--text-lg);
}

.stempelwerk-billing__invoice-date {
	display: block;
}

.stempelwerk-billing__invoice-foot p {
	margin: 0;
}
</style>
