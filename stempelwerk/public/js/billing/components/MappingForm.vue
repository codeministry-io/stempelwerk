<template>
	<div
		ref="panel"
		class="stempelwerk-billing__mapping"
		:class="{ 'stempelwerk-billing__sheet': layout === 'mobile' }"
		role="dialog"
		:aria-modal="layout === 'mobile' ? 'true' : undefined"
		aria-labelledby="stempelwerk-billing-mapping-title"
		@keydown="on_key"
	>
		<form v-if="part" class="stempelwerk-billing__form" novalidate @submit.prevent="save">
			<h3 id="stempelwerk-billing-mapping-title" class="stempelwerk-billing__form-title">{{ __("Map the {0}", [kimai_label(part)]) }}</h3>
			<div v-if="kinds.length > 1" class="stempelwerk-billing__mapping-kinds" role="group" :aria-label="__('Missing parts')">
				<button
					v-for="kind in kinds"
					:key="kind"
					type="button"
					class="btn btn-xs"
					:class="kind === part.kind ? 'btn-primary' : 'btn-default'"
					:aria-pressed="kind === part.kind ? 'true' : 'false'"
					@click="store.open_mapping(row.key, kind)"
				>{{ missing_text([kind]) }}</button>
			</div>
			<p class="stempelwerk-billing__mapping-missing">{{ missing_text([part.kind]) }}</p>
			<div class="stempelwerk-billing__mapping-field">
				<div ref="field"></div>
				<label v-if="fallback" class="stempelwerk-billing__note">
					<span>{{ doctype_label(part.doctype) }}</span>
					<input v-model="target" class="form-control" type="text" />
				</label>
			</div>
			<p id="stempelwerk-billing-mapping-scope" class="stempelwerk-billing__mapping-scope">{{ applies_to(part) }}</p>
			<p v-if="message" class="text-danger stempelwerk-billing__form-error" role="alert">{{ message }}</p>
			<div class="stempelwerk-billing__form-actions">
				<button type="button" class="btn btn-default btn-sm" @click="cancel">{{ __("Cancel") }}</button>
				<button
					type="submit"
					class="btn btn-primary btn-sm"
					:disabled="!request.ok || state.changing"
					aria-describedby="stempelwerk-billing-mapping-scope"
				>{{ __("Save mapping") }}</button>
				<span v-if="!request.ok && !message" class="stempelwerk-billing__form-why">{{ request.error }}</span>
			</div>
		</form>
	</div>
</template>

<script setup>
// The mapping of exactly the missing part of an unmapped entry, in place below the row (a modal sheet below 768
// pixels): the Kimai value, a Link control of the desk for the part's DocType (link_control.js, injected so the form
// renders without the desk), and the sentence that the mapping applies to every entry of that Kimai value and to
// future fetches. Enter saves, Escape cancels; afterwards the focus goes back to the row.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { entry_source, entry_view, missing_text, part_kind } from "../entry_list.js";
import { LINK_CONTROL_KEY, create_link_control } from "../link_control.js";
import { applies_to, doctype_label, kimai_label, mapping_part, mapping_request } from "../mapping_form.js";
import { STORE_KEY } from "../store.js";

defineProps({ layout: { type: String, default: null } });

const store = inject(STORE_KEY);
const make_control = inject(LINK_CONTROL_KEY, create_link_control);
const state = store.state;
const panel = ref(null);
const field = ref(null);
const target = ref("");
const fallback = ref(false);
let control = null;

const row = computed(() => {
	const form = state.form;
	if (!form || form.kind !== "map") return null;
	return entry_view(entry_source(state)).rows.find((each) => each.key === form.reference) || null;
});
// The answer's missing_values count the entries a mapping of each Kimai value takes in.
const part = computed(() => {
	if (!row.value) return null;
	const answer = entry_source(state);
	return mapping_part(row.value, state.form.part, answer && answer.missing_values);
});
const kinds = computed(() => (row.value ? row.value.missing.map(part_kind) : []));
const request = computed(() => (part.value ? mapping_request(part.value, target.value) : { ok: false, error: "" }));
const message = computed(() => state.change_error || "");

function mount_control() {
	if (control) control.destroy();
	control = null;
	target.value = "";
	if (!part.value || !field.value) return;
	control = make_control(field.value, {
		label: doctype_label(part.value.doctype),
		fieldname: "stempelwerk_mapping_target",
		doctype: part.value.doctype,
		on_change: (value) => (target.value = value),
	});
	fallback.value = !control;
	if (control) control.focus();
}

onMounted(() => nextTick(mount_control));
watch(() => part.value && `${part.value.kind}`, () => nextTick(mount_control));
onBeforeUnmount(() => control && control.destroy());

async function save() {
	if (!request.value.ok) return;
	const reference = row.value.key;
	if (await store.map_part(request.value.value)) store.request_focus(reference);
}

function cancel() {
	const reference = row.value && row.value.key;
	store.close_form();
	if (reference) store.request_focus(reference);
}

function on_key(event) {
	if (event.key === "Escape") {
		event.preventDefault();
		event.stopPropagation();
		cancel();
		return;
	}
	if (event.key !== "Tab" || !panel.value) return;
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next === null) return;
	event.preventDefault();
	items[next].focus();
}
</script>

<style>
.stempelwerk-billing__mapping-kinds {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}

.stempelwerk-billing__mapping-missing {
	margin: 0;
	font-weight: 600;
}

.stempelwerk-billing__mapping-scope {
	margin: 0;
	color: var(--text-muted);
	font-size: var(--text-sm);
}
</style>
