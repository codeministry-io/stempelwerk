<template>
	<div
		ref="panel"
		class="stempelwerk-billing__exclude"
		:class="layout === 'mobile' ? 'stempelwerk-billing__sheet' : 'stempelwerk-billing__popover'"
		role="dialog"
		:aria-modal="layout === 'mobile' ? 'true' : undefined"
		aria-labelledby="stempelwerk-billing-exclude-title"
		@keydown="on_key"
	>
		<form class="stempelwerk-billing__form" novalidate @submit.prevent="confirm">
			<h3 id="stempelwerk-billing-exclude-title" class="stempelwerk-billing__form-title">{{ exclude_title(references.length) }}</h3>
			<fieldset class="stempelwerk-billing__reasons">
				<legend>{{ __("Reason") }}</legend>
				<label v-for="reason in choices" :key="reason.value" class="stempelwerk-billing__reason">
					<input v-model="choice" type="radio" name="stempelwerk-billing-reason" :value="reason.value" />
					<span>{{ reason.label }}</span>
				</label>
			</fieldset>
			<label class="stempelwerk-billing__note">
				<span>{{ choice === "other" ? __("Description (required)") : __("Note (optional)") }}</span>
				<textarea
					v-model="note"
					class="form-control"
					rows="2"
					:maxlength="MAX_REASON"
					:aria-required="choice === 'other' ? 'true' : 'false'"
					:aria-describedby="message ? 'stempelwerk-billing-exclude-error' : undefined"
				></textarea>
			</label>
			<p v-if="message" id="stempelwerk-billing-exclude-error" class="text-danger stempelwerk-billing__form-error" role="alert">
				{{ message }}
			</p>
			<div class="stempelwerk-billing__form-actions">
				<button type="button" class="btn btn-default btn-sm" @click="cancel">{{ __("Cancel") }}</button>
				<button type="submit" class="btn btn-primary btn-sm" :disabled="!check.ok || state.changing" :aria-describedby="check.ok ? undefined : 'stempelwerk-billing-exclude-why'">
					{{ __("Exclude") }}
				</button>
				<span v-if="!check.ok" id="stempelwerk-billing-exclude-why" class="stempelwerk-billing__form-why">{{ check.error }}</span>
			</div>
		</form>
	</div>
</template>

<script setup>
// The exclude form: a modal bottom sheet below 768 pixels, a popover dialog wider (the layout class of the shell
// decides the look). A reason is required (quick choice or free text, exclude_form.js); the exclusion itself goes
// through the store. The focus stays inside while it is open and goes back to where it came from when it closes.
import { computed, inject, nextTick, ref, watch } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { MAX_REASON, exclude_title, exclusion, reasons } from "../exclude_form.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });
const emit = defineEmits(["done"]);

const store = inject(STORE_KEY);
const state = store.state;
const panel = ref(null);
const choices = reasons();
const choice = ref(null);
const note = ref("");
const touched = ref(false);
let opener = null;

const open = computed(() => Boolean(state.form && state.form.kind === "exclude"));
const references = computed(() => (open.value ? state.form.references : []));
const check = computed(() => exclusion(choice.value, note.value));
// The server's refusal stays until the form changes; a missing reason is said once the person tried to confirm.
const message = computed(() => state.change_error || (touched.value && !check.value.ok ? check.value.error : ""));

watch(open, (now) => {
	if (now) {
		choice.value = null;
		note.value = "";
		touched.value = false;
		opener = document.activeElement;
		nextTick(() => {
			const first = panel.value && panel.value.querySelector("input");
			if (first) first.focus();
		});
	} else if (opener && opener.isConnected) {
		opener.focus();
	}
});

async function confirm() {
	touched.value = true;
	if (!check.value.ok) return;
	const chosen = [...references.value];
	if (await store.exclude(chosen, check.value.reason)) {
		opener = null;
		emit("done", chosen);
	}
}

function cancel() {
	store.close_form();
}

function on_key(event) {
	if (event.key === "Escape") {
		event.preventDefault();
		event.stopPropagation();
		cancel();
		return;
	}
	if (event.key !== "Tab") return;
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next === null) return;
	event.preventDefault();
	items[next].focus();
}
</script>

<style>
.stempelwerk-billing__popover,
.stempelwerk-billing__sheet {
	z-index: 3;
	padding: 16px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-billing__sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	max-height: 85vh;
	overflow-y: auto;
	padding-bottom: calc(16px + env(safe-area-inset-bottom));
	border-bottom-right-radius: 0;
	border-bottom-left-radius: 0;
}

.stempelwerk-billing__form {
	display: grid;
	gap: 12px;
}

.stempelwerk-billing__form-title {
	margin: 0;
	font-size: var(--text-lg);
}

.stempelwerk-billing__reasons {
	display: flex;
	flex-wrap: wrap;
	gap: 4px 12px;
	margin: 0;
	padding: 0;
	border: 0;
}

.stempelwerk-billing__reasons legend {
	margin-bottom: 4px;
	font-size: var(--text-sm);
	color: var(--text-muted);
}

.stempelwerk-billing__reason {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	min-height: 44px;
	margin: 0;
}

.stempelwerk-billing__note {
	display: grid;
	gap: 4px;
	margin: 0;
	font-size: var(--text-sm);
	color: var(--text-muted);
}

.stempelwerk-billing__form-error {
	margin: 0;
}

.stempelwerk-billing__form-actions {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.stempelwerk-billing__form-why {
	color: var(--text-muted);
	font-size: var(--text-sm);
}
</style>
