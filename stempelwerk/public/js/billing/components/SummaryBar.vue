<template>
	<section v-if="!unassigned" class="stempelwerk-billing__summary-bar" :class="`stempelwerk-billing__summary-bar--${summary.state}`" :aria-label="__('Summary')">
		<div v-if="summary.state === 'done'" class="stempelwerk-billing__success">
			<h3 ref="success" class="stempelwerk-billing__success-title" tabindex="-1">✓ <template v-for="(part, index) in success_parts" :key="index"><span v-if="part.name" class="stempelwerk-billing__success-name">{{ part.text }}</span><template v-else>{{ part.text }}</template></template></h3>
			<div class="stempelwerk-billing__actions">
				<a class="btn btn-primary btn-sm" :href="summary.invoice_url">{{ __("Open draft {0}", [summary.invoice]) }}</a>
				<a v-if="summary.report" class="btn btn-default btn-sm" :href="summary.report" target="_blank" rel="noopener">
					{{ __("Activity report (PDF)") }}
				</a>
			</div>
		</div>
		<template v-else>
			<p v-if="summary.figures" class="stempelwerk-billing__figures">
				<span>{{ summary.figures.hours }}</span>
				<span v-if="summary.figures.rounding">{{ __("{0} rounding", [summary.figures.rounding]) }}</span>
				<strong class="stempelwerk-billing__figures-amount">{{ summary.figures.amount }}</strong>
			</p>
			<p v-if="summary.figures && summary.figures.stale" class="stempelwerk-billing__figures-note">{{ summary.figures.stale }}</p>
			<div class="stempelwerk-billing__summary-actions">
				<button
					type="button"
					class="btn btn-primary btn-sm stempelwerk-billing__create"
					:disabled="!can_create"
					:aria-describedby="summary.reason ? reason_id : undefined"
					@click="store.create_draft()"
				>
					<span v-if="summary.state === 'busy'" class="stempelwerk-billing__spinner" aria-hidden="true"></span>
					{{ button_label(summary.state) }}
				</button>
				<span v-if="summary.reason" :id="reason_id" class="stempelwerk-billing__summary-reason" :role="summary.state === 'error' ? 'alert' : undefined">
					{{ summary.reason }}
				</span>
				<button v-if="first_target" type="button" class="btn btn-link btn-sm" @click="go_to_first">
					{{ __("Go to the first") }}
				</button>
			</div>
		</template>
	</section>
</template>

<script setup>
// The sums of the preview and "Create draft": disabled with its reason beside it (aria-describedby) while the
// customer is blocked, busy while the draft is made, and the success with the links to the draft and its report,
// where the focus goes (summary_bar.js). Creating goes through the store, which the shortcut Ctrl/Cmd+Enter calls too.
import { computed, inject, nextTick, onMounted, ref, watch } from "vue";
import { entry_source, entry_view } from "../entry_list.js";
import { currency_numbers } from "../format.js";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";
import { button_label, first_blocking, sentence_parts, summary_state } from "../summary_bar.js";

const props = defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
// The amounts in the currency the preview names; the entries without a customer have no sums and no draft.
const numbers = computed(() => currency_numbers(state.preview && state.preview.currency));
const unassigned = computed(() => is_unassigned(state.route));
const success = ref(null);
const success_parts = computed(() => sentence_parts(summary.value.reason, summary.value.invoice));
const reason_id = "stempelwerk-billing-summary-reason";

const summary = computed(() =>
	summary_state(
		{ customer: state.route.customer, preview: state.preview, customer_error: state.customer_error, draft: state.draft },
		numbers.value
	)
);
const can_create = computed(() => summary.value.state === "ready" || summary.value.state === "error");
// The first entry that stands for the block: an unmapped one, or one of another company (summary_bar.js).
const first_target = computed(() => first_blocking(summary.value.code, entry_view(entry_source(state))));

function go_to_first() {
	const key = first_target.value;
	// Below the three columns the entries are a tab of their own and are opened first.
	if (state.route.tab === "preview" && props.layout !== "desktop") store.switch_tab("entries");
	store.request_focus(key);
}

function ensure() {
	if (state.route.customer && !state.preview && !state.customer_error) store.load_preview();
}
onMounted(ensure);
watch(() => [state.route.customer, Boolean(state.preview)], ensure);

// A changed sum is said once to screen readers; the success moves the focus to its heading.
watch(
	() => summary.value.figures && summary.value.figures.amount,
	(amount, before) => {
		if (amount && before && amount !== before) store.announce(`${summary.value.figures.hours} · ${amount}`);
	}
);
watch(
	() => summary.value.state,
	(now) => {
		if (now === "done") nextTick(() => success.value && success.value.focus());
	}
);
</script>

<style>
.stempelwerk-billing__summary-bar {
	position: sticky;
	bottom: 0;
	z-index: 1;
	display: grid;
	gap: 8px;
	padding: 12px;
	background: var(--fg-color);
	border-top: 1px solid var(--border-color);
}

.stempelwerk-billing--mobile .stempelwerk-billing__summary-bar {
	padding-bottom: calc(12px + env(safe-area-inset-bottom));
}

.stempelwerk-billing__figures {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	gap: 4px 12px;
	margin: 0;
	font-variant-numeric: tabular-nums;
}

.stempelwerk-billing__figures-amount {
	margin-left: auto;
	font-size: var(--text-lg);
}

/* Why the total is below the list: stale entries are listed but not billed. */
.stempelwerk-billing__figures-note {
	margin: 0;
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__summary-actions {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.stempelwerk-billing__summary-reason {
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__summary-bar--error .stempelwerk-billing__summary-reason {
	color: var(--text-color);
	font-weight: 600;
}

.stempelwerk-billing__success {
	display: grid;
	gap: 8px;
	padding-left: 12px;
	border-left: 3px solid var(--green-500);
}

/* Balanced lines instead of a last word alone on the second one; the invoice name never breaks inside. */
.stempelwerk-billing__success-title {
	margin: 0;
	font-size: var(--text-lg);
	text-wrap: balance;
}

.stempelwerk-billing__success-name {
	white-space: nowrap;
}

.stempelwerk-billing__spinner {
	display: inline-block;
	width: 12px;
	height: 12px;
	margin-right: 4px;
	border: 2px solid currentColor;
	border-right-color: transparent;
	border-radius: 50%;
	animation: stempelwerk-billing-spin 720ms linear infinite;
}

@keyframes stempelwerk-billing-spin {
	to {
		transform: rotate(360deg);
	}
}

@media (prefers-reduced-motion: reduce) {
	.stempelwerk-billing__spinner {
		animation-duration: 2s;
	}
}
</style>
