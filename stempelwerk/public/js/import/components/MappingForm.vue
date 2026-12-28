<template>
	<div class="stempelwerk-import__mapping-place" @keydown="on_key">
		<div v-if="sheet" class="stempelwerk-import__sheet-backdrop" aria-hidden="true" @click="cancel"></div>
		<div
			ref="panel"
			class="stempelwerk-import__mapping"
			:class="{ 'stempelwerk-import__sheet': sheet }"
			:style="sheet ? { bottom: `${keyboard}px` } : undefined"
			role="dialog"
			:aria-modal="sheet ? 'true' : undefined"
			aria-labelledby="stempelwerk-import-mapping-title"
		>
			<div v-if="sheet" class="stempelwerk-import__sheet-grip" aria-hidden="true"></div>
			<form v-if="part" class="stempelwerk-import__mapping-form" novalidate @submit.prevent="save">
				<h3 id="stempelwerk-import-mapping-title" class="stempelwerk-import__mapping-title">{{ __("Map the {0}", [kimai_label(part)]) }}</h3>
				<p v-if="names_company(state)" class="stempelwerk-import__mapping-scope">{{ __("Company: {0}", [entry.company]) }}</p>
				<div v-if="kinds.length > 1" class="stempelwerk-import__mapping-kinds" role="group" :aria-label="__('Missing parts')">
					<button
						v-for="each in kinds"
						:key="each"
						type="button"
						class="btn btn-xs"
						:class="each === part.kind ? 'btn-primary' : 'btn-default'"
						:aria-pressed="each === part.kind ? 'true' : 'false'"
						@click="store.open_mapping(entry.timesheet, each)"
					>{{ kind_label(each) }}</button>
				</div>
				<div class="stempelwerk-import__mapping-field">
					<div ref="field"></div>
					<label v-if="fallback" class="stempelwerk-import__mapping-fallback">
						<span>{{ doctype_label(part.doctype) }}</span>
						<input v-model="target" class="form-control" type="text" />
					</label>
				</div>
				<p id="stempelwerk-import-mapping-scope" class="stempelwerk-import__mapping-scope">{{ applies_to(part) }}</p>
				<p v-if="failure.text" class="text-danger stempelwerk-import__mapping-error" role="alert">{{ failure.text }}</p>
				<div class="stempelwerk-import__mapping-actions">
					<span v-if="!request.ok && !failure.text" class="stempelwerk-import__mapping-why">{{ request.error }}</span>
					<button type="button" class="btn btn-default btn-sm" @click="cancel">{{ __("Cancel") }}</button>
					<button
						type="submit"
						class="btn btn-primary btn-sm"
						:disabled="!request.ok || state.saving || failure.blocked || undefined"
						:aria-busy="state.saving ? 'true' : 'false'"
						aria-describedby="stempelwerk-import-mapping-scope"
					>{{ __("Save mapping") }}</button>
				</div>
			</form>
		</div>
	</div>
</template>

<script setup>
// The mapping of exactly the missing part of an unmapped entry: the same form in every width, a modal bottom sheet
// below 768 pixels and a row below the entry from there (EntryList.vue places it). It names the Kimai value, holds
// a Link control of the desk for the part's DocType (link_control.js, injected so the form renders without the
// desk) and says that the mapping applies to every entry of that Kimai value and to future fetches. Enter saves,
// Escape cancels; afterwards the focus goes back to the row. A failure stands in the form, which stays open; a user
// who may not create a Kimai Mapping reads that and cannot send again.
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { LINK_CONTROL_KEY, create_link_control } from "../link_control.js";
import { names_company } from "../connections.js";
import { applies_to, doctype_label, form_error, kimai_label, kind_label, mapping_part, mapping_request } from "../mapping_form.js";
import { STORE_KEY } from "../store.js";

const props = defineProps({
	// The entry as the server sent it, and the kind of its missing parts the form is open on.
	entry: { type: Object, required: true },
	kind: { type: String, required: true },
	layout: { type: String, default: null },
});

const store = inject(STORE_KEY);
const make_control = inject(LINK_CONTROL_KEY, create_link_control);
const state = store.state;
const panel = ref(null);
const field = ref(null);
const target = ref("");
const fallback = ref(false);
// The height the on-screen keyboard takes from the bottom of the window; the sheet stands above it.
const keyboard = ref(0);
let control = null;

const sheet = computed(() => props.layout === "mobile");
const part = computed(() => mapping_part(props.entry, props.kind));
const kinds = computed(() => props.entry.missing || []);
const request = computed(() => (part.value ? mapping_request(part.value, target.value) : { ok: false, error: "" }));
const failure = computed(() => form_error(state.form_error));

function mount_control() {
	if (control) control.destroy();
	control = null;
	target.value = "";
	if (!part.value || !field.value) return;
	control = make_control(field.value, {
		label: doctype_label(part.value.doctype),
		fieldname: "stempelwerk_mapping_target",
		doctype: part.value.doctype,
		company: part.value.company,
		on_change: (value) => (target.value = value),
	});
	fallback.value = !control;
	if (control) control.focus();
	else nextTick(() => {
		const input = panel.value && panel.value.querySelector("input");
		if (input) input.focus();
	});
}

// The visual viewport shrinks while the on-screen keyboard is up; the fixed sheet would stay behind it.
function follow_keyboard() {
	const view = window.visualViewport;
	keyboard.value = view ? Math.max(0, Math.round(window.innerHeight - view.height - view.offsetTop)) : 0;
}

onMounted(() => {
	nextTick(mount_control);
	if (window.visualViewport) {
		window.visualViewport.addEventListener("resize", follow_keyboard);
		window.visualViewport.addEventListener("scroll", follow_keyboard);
		follow_keyboard();
	}
});
watch(
	() => `${props.entry.timesheet}|${props.kind}`,
	() => nextTick(mount_control)
);
onBeforeUnmount(() => {
	if (control) control.destroy();
	if (window.visualViewport) {
		window.visualViewport.removeEventListener("resize", follow_keyboard);
		window.visualViewport.removeEventListener("scroll", follow_keyboard);
	}
});

function save() {
	if (request.value.ok && !failure.value.blocked) store.save_mapping(request.value.value);
}

function cancel() {
	const key = props.entry.timesheet;
	store.close_form();
	store.request_focus(key);
}

// Escape cancels in every width; in the modal sheet Tab stays inside.
function on_key(event) {
	if (event.key === "Escape") {
		event.preventDefault();
		event.stopPropagation();
		cancel();
		return;
	}
	if (event.key !== "Tab" || !sheet.value || !panel.value) return;
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next === null) return;
	event.preventDefault();
	items[next].focus();
}
</script>

<style>
.stempelwerk-import__mapping {
	padding: 12px;
	color: var(--text-color);
}

.stempelwerk-import__mapping-form {
	display: grid;
	gap: 8px;
	min-width: 0;
}

.stempelwerk-import__mapping-title {
	margin: 0;
	font-size: var(--text-base);
	font-weight: 600;
	overflow-wrap: anywhere;
}

.stempelwerk-import__mapping-kinds {
	display: flex;
	flex-wrap: wrap;
	gap: 4px;
}

.stempelwerk-import__mapping-field .frappe-control,
.stempelwerk-import__mapping-field .form-group {
	margin-bottom: 0;
}

.stempelwerk-import__mapping-fallback {
	display: grid;
	gap: 4px;
	margin: 0;
	color: var(--text-muted);
	font-size: var(--text-sm);
	font-weight: 400;
}

.stempelwerk-import--mobile .stempelwerk-import__mapping-field input,
.stempelwerk-import--tablet .stempelwerk-import__mapping-field input {
	min-height: 44px;
}

.stempelwerk-import__mapping-scope,
.stempelwerk-import__mapping-why {
	margin: 0;
	color: var(--text-muted);
	font-size: var(--text-sm);
}

.stempelwerk-import__mapping-error {
	margin: 0;
}

.stempelwerk-import__mapping-actions {
	display: flex;
	align-items: center;
	justify-content: flex-end;
	gap: 8px;
}

.stempelwerk-import__mapping-why {
	flex: 1 1 auto;
	min-width: 0;
}

/* From 1200 pixels the form starts at the edge of the column of the customer (date 80 and person 136 pixels,
   entry_list.js), its field is 320 pixels wide and it unfolds in 180 ms. */
.stempelwerk-import--desktop .stempelwerk-import__mapping {
	padding-left: 228px;
	animation: stempelwerk-import-unfold var(--stempelwerk-import-duration-medium, 180ms) var(--stempelwerk-import-ease, ease-out);
}

.stempelwerk-import--desktop .stempelwerk-import__mapping-field {
	width: 320px;
	max-width: 100%;
}

@keyframes stempelwerk-import-unfold {
	from {
		opacity: 0;
		transform: translateY(-4px);
	}
}

/* Below 768 pixels: a bottom sheet over a dimmed page, with a grip; the two buttons share its width. */
.stempelwerk-import__sheet {
	position: fixed;
	right: 0;
	bottom: 0;
	left: 0;
	z-index: 1030;
	max-height: 80vh;
	overflow-y: auto;
	padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg) var(--border-radius-lg) 0 0;
	animation: stempelwerk-import-sheet var(--stempelwerk-import-duration-long) var(--stempelwerk-import-ease);
}

.stempelwerk-import__sheet-grip {
	width: 36px;
	height: 4px;
	margin: 0 auto 8px;
	border-radius: 2px;
	background: var(--border-color);
}

.stempelwerk-import__sheet-backdrop {
	position: fixed;
	inset: 0;
	z-index: 1029;
	background: var(--text-color);
	opacity: 0.32;
}

.stempelwerk-import__sheet .stempelwerk-import__mapping-actions {
	display: grid;
	grid-template-columns: 1fr 1fr;
}

.stempelwerk-import__sheet .stempelwerk-import__mapping-why {
	grid-column: 1 / -1;
}
</style>
