<template>
	<div v-if="layout !== 'mobile' || open" class="stempelwerk-import__shortcuts" @keydown="on_key">
		<button
			v-if="layout !== 'mobile'"
			ref="trigger"
			type="button"
			class="btn btn-default btn-sm stempelwerk-import__shortcuts-trigger"
			aria-haspopup="dialog"
			:aria-expanded="open ? 'true' : 'false'"
			aria-controls="stempelwerk-import-shortcuts"
			:aria-label="__('Keyboard shortcuts')"
			:title="__('Keyboard shortcuts')"
			data-shortcut="help"
			@click="toggle"
		>
			<span aria-hidden="true">?</span>
		</button>
		<div v-if="open && layout === 'mobile'" class="stempelwerk-import__sheet-backdrop" aria-hidden="true" @click="close"></div>
		<div
			v-if="open"
			id="stempelwerk-import-shortcuts"
			ref="panel"
			class="stempelwerk-import__shortcuts-panel"
			:class="{ 'stempelwerk-import__sheet': layout === 'mobile' }"
			role="dialog"
			:aria-modal="layout === 'mobile' ? 'true' : undefined"
			aria-labelledby="stempelwerk-import-shortcuts-title"
		>
			<div v-if="layout === 'mobile'" class="stempelwerk-import__sheet-grip" aria-hidden="true"></div>
			<h3 id="stempelwerk-import-shortcuts-title" class="stempelwerk-import__shortcuts-title">{{ __("Keyboard shortcuts") }}</h3>
			<table class="stempelwerk-import__shortcuts-table">
				<tbody>
					<tr v-for="row in rows" :key="row.text">
						<th scope="row">
							<template v-for="(label, index) in row.keys" :key="label"><span v-if="index" aria-hidden="true"> / </span><kbd>{{ label }}</kbd></template>
						</th>
						<td>{{ row.text }}</td>
					</tr>
				</tbody>
			</table>
			<button ref="close_button" type="button" class="btn btn-default btn-sm" @click="close">{{ __("Close") }}</button>
		</div>
	</div>
</template>

<script setup>
// The shortcut help: from 768 pixels behind a visible button in the toolbar, below it an item in the menu of the
// page's head (Import.vue adds it), which opens the same list as a bottom sheet. The rows come from the one table
// of keyboard.js, the same the desk's own shortcut dialog lists, so the two never drift. Escape closes it and the
// focus goes back to where it was; Tab stays inside while it is open (dialog.js).
import { computed, nextTick, ref } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { help_rows } from "../keyboard.js";

const props = defineProps({
	layout: { type: String, default: null },
	// Open from the start, for a renderer that cannot click.
	initially_open: { type: Boolean, default: false },
});

const open = ref(props.initially_open);
const trigger = ref(null);
const panel = ref(null);
const close_button = ref(null);
const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || "");
const rows = computed(() => help_rows(mac));
// What held the focus before the help opened; it goes back there, to the button if nothing else did.
let before = null;

function show() {
	if (open.value) return;
	before = document.activeElement;
	open.value = true;
	nextTick(() => close_button.value && close_button.value.focus());
}

function close() {
	if (!open.value) return;
	open.value = false;
	const back = before && before.isConnected && before !== document.body ? before : trigger.value;
	before = null;
	nextTick(() => back && back.focus());
}

function toggle() {
	if (open.value) close();
	else show();
}

function on_key(event) {
	if (!open.value) return;
	if (event.key === "Escape") {
		event.preventDefault();
		event.stopPropagation();
		close();
		return;
	}
	if (event.key !== "Tab" || !panel.value) return;
	const items = [...panel.value.querySelectorAll(FOCUSABLE)];
	const next = trap_index(items.indexOf(document.activeElement), items.length, event.shiftKey);
	if (next === null) return;
	event.preventDefault();
	items[next].focus();
}

defineExpose({ show, close });
</script>

<style>
.stempelwerk-import__shortcuts {
	position: relative;
	flex: 0 0 auto;
}

/* Below 768 pixels the help has no button and its sheet is fixed: it takes no place in the line it stands in. */
.stempelwerk-import--mobile .stempelwerk-import__shortcuts {
	position: absolute;
	width: 0;
	height: 0;
}

.stempelwerk-import__shortcuts-trigger {
	font-weight: 600;
}

.stempelwerk-import__shortcuts-panel {
	display: grid;
	gap: 8px;
	justify-items: start;
	color: var(--text-color);
}

.stempelwerk-import__shortcuts-panel:not(.stempelwerk-import__sheet) {
	position: absolute;
	z-index: 10;
	top: calc(100% + 4px);
	right: 0;
	width: min(440px, calc(100vw - 32px));
	padding: 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
	box-shadow: var(--shadow-md);
}

.stempelwerk-import__shortcuts-title {
	margin: 0;
	font-size: var(--text-base);
	font-weight: 600;
}

.stempelwerk-import__shortcuts-table {
	width: 100%;
	border-collapse: collapse;
	font-size: var(--text-sm);
}

.stempelwerk-import__shortcuts-table :is(th, td) {
	padding: 4px 8px 4px 0;
	border-bottom: 1px solid var(--border-color);
	text-align: left;
	vertical-align: top;
	font-weight: 400;
}

.stempelwerk-import__shortcuts-table th {
	white-space: nowrap;
}

.stempelwerk-import__shortcuts-table kbd {
	font-size: var(--text-sm);
}
</style>
