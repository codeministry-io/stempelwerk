<template>
	<div class="stempelwerk-billing__shortcuts" @keydown="on_key">
		<button
			ref="trigger"
			type="button"
			class="btn btn-default btn-sm"
			aria-haspopup="dialog"
			:aria-expanded="open ? 'true' : 'false'"
			aria-controls="stempelwerk-billing-shortcuts"
			@click="toggle"
		>{{ __("Keyboard shortcuts") }}</button>
		<div
			v-if="open"
			id="stempelwerk-billing-shortcuts"
			ref="panel"
			class="stempelwerk-billing__shortcuts-panel"
			role="dialog"
			aria-labelledby="stempelwerk-billing-shortcuts-title"
		>
			<h3 id="stempelwerk-billing-shortcuts-title" class="stempelwerk-billing__form-title">{{ __("Keyboard shortcuts") }}</h3>
			<table class="table table-sm stempelwerk-billing__shortcuts-table">
				<tbody>
					<tr v-for="row in rows" :key="row.text">
						<td><template v-for="(label, index) in row.keys" :key="label"><span v-if="index"> / </span><kbd>{{ label }}</kbd></template></td>
						<td>{{ row.text }}</td>
					</tr>
				</tbody>
			</table>
			<button ref="close_button" type="button" class="btn btn-default btn-sm" @click="close">{{ __("Close") }}</button>
		</div>
	</div>
</template>

<script setup>
// The shortcut help behind a visible button: the rows come from the one table of keyboard.js, the same the desk's
// own shortcut dialog lists, so the two never drift. Escape closes it and the focus goes back to the button; Tab stays
// inside while it is open (dialog.js).
import { computed, nextTick, ref } from "vue";
import { FOCUSABLE, trap_index } from "../dialog.js";
import { help_rows } from "../keyboard.js";

const open = ref(false);
const trigger = ref(null);
const panel = ref(null);
const close_button = ref(null);
const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || "");
const rows = computed(() => help_rows(mac));

function toggle() {
	if (open.value) return close();
	open.value = true;
	nextTick(() => close_button.value && close_button.value.focus());
}

function close() {
	open.value = false;
	nextTick(() => trigger.value && trigger.value.focus());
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
</script>

<style>
.stempelwerk-billing__shortcuts {
	position: relative;
}

.stempelwerk-billing__shortcuts-panel {
	position: absolute;
	z-index: 10;
	right: 0;
	width: min(420px, calc(100vw - 32px));
	margin-top: 4px;
	padding: 12px;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-lg);
}

.stempelwerk-billing__shortcuts-table kbd {
	font-size: var(--text-sm);
}
</style>
