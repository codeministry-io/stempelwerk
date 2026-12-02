<template>
	<div v-if="!unassigned" class="stempelwerk-billing__options" role="group" :aria-label="__('Invoice options')">
		<div class="stempelwerk-billing__option">
			<span :id="`${id}-rule`" class="stempelwerk-billing__option-label">{{ __("Rounding") }}</span>
			<div ref="segments" class="stempelwerk-billing__segments" role="radiogroup" :aria-labelledby="`${id}-rule`" @keydown="on_key">
				<button
					v-for="option in rules"
					:key="option.value"
					type="button"
					role="radio"
					class="btn btn-xs"
					:class="option.pressed ? 'btn-primary' : 'btn-default'"
					:aria-checked="option.pressed ? 'true' : 'false'"
					:tabindex="option.pressed ? 0 : -1"
					:disabled="state.loading"
					@click="store.set_rule(option.value)"
				>{{ option.label }}</button>
			</div>
		</div>
		<label class="stempelwerk-billing__option">
			<span class="stempelwerk-billing__option-label">{{ __("Grouping") }}</span>
			<select
				class="form-control input-xs stempelwerk-billing__grouping"
				:value="state.route.grouping"
				:disabled="state.loading"
				@change="store.set_grouping($event.target.value)"
			>
				<option v-for="option in groupings" :key="option.value" :value="option.value" :selected="option.selected">
					{{ option.label }}
				</option>
			</select>
		</label>
	</div>
</template>

<script setup>
// Rounding as a segmented control (a radio group with a roving tabindex) and grouping as a select, both for the
// whole page; the store saves the choice in the user's settings and asks the server again (options_bar.js).
import { computed, inject, nextTick, ref } from "vue";
import { grouping_options, rule_options, segment_target } from "../options_bar.js";
import { is_unassigned } from "../route.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const state = store.state;
// Rounding and grouping price an invoice; the entries without a customer are never priced.
const unassigned = computed(() => is_unassigned(state.route));
const id = "stempelwerk-billing-options";
const segments = ref(null);
const rules = computed(() => rule_options(state.route.rule));
const groupings = computed(() => grouping_options(state.route.grouping));

function on_key(event) {
	const index = rules.value.findIndex((option) => option.pressed);
	const target = segment_target(event.key, Math.max(index, 0), rules.value.length);
	if (target === null) return;
	event.preventDefault();
	store.set_rule(rules.value[target].value);
	nextTick(() => {
		const button = segments.value && segments.value.querySelectorAll('[role="radio"]')[target];
		if (button) button.focus();
	});
}
</script>

<style>
.stempelwerk-billing__options {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px 16px;
}

.stempelwerk-billing__option {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	margin: 0;
}

.stempelwerk-billing__option-label {
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-billing__segments {
	display: inline-flex;
}

.stempelwerk-billing__segments .btn {
	min-width: 44px;
	border-radius: 0;
}

.stempelwerk-billing__segments .btn:first-child {
	border-radius: var(--border-radius) 0 0 var(--border-radius);
}

.stempelwerk-billing__segments .btn:last-child {
	border-radius: 0 var(--border-radius) var(--border-radius) 0;
}

.stempelwerk-billing__grouping {
	width: auto;
}
</style>
