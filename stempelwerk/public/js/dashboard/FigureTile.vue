<template>
	<div v-if="tile.status === 'loading'" class="stempelwerk-dashboard__tile stempelwerk-dashboard__card" :data-tile="tile.key" data-status="loading" aria-hidden="true">
		<span class="stempelwerk-dashboard__tile-label"><span class="stempelwerk-dashboard__shape stempelwerk-dashboard__shape--label"></span></span>
		<span class="stempelwerk-dashboard__tile-value"><span class="stempelwerk-dashboard__shape stempelwerk-dashboard__shape--value"></span></span>
		<span class="stempelwerk-dashboard__below"><span class="stempelwerk-dashboard__shape stempelwerk-dashboard__shape--below"></span></span>
	</div>
	<a v-else class="stempelwerk-dashboard__tile stempelwerk-dashboard__card" :href="tile.href" :aria-label="tile.name" :data-tile="tile.key" :data-status="tile.status">
		<span class="stempelwerk-dashboard__tile-label">
			<span v-if="tile.tone" class="indicator" :class="tile.tone"></span>
			<span>{{ tile.label }}</span>
		</span>
		<span class="stempelwerk-dashboard__tile-value">
			<span>{{ tile.value }}</span>
			<span v-if="tile.unit" class="stempelwerk-dashboard__tile-unit">{{ tile.unit }}</span>
		</span>
		<span class="stempelwerk-dashboard__below">{{ tile.sub }}</span>
	</a>
</template>

<script setup>
// One figure of the dashboard, the whole tile a link to the entries it counts. What it says in which state, and the
// name a screen reader hears, comes from dashboard.js (tiles). While its number is on its way it is a shape of the
// same size.
defineProps({ tile: { type: Object, required: true } });
</script>

<style>
.stempelwerk-dashboard__tile {
	display: flex;
	flex-direction: column;
	gap: 4px;
	padding: var(--padding-md);
	color: var(--text-color);
	text-decoration: none;
	transition: border-color var(--stempelwerk-import-duration-short) var(--stempelwerk-import-ease);
}

.stempelwerk-dashboard a.stempelwerk-dashboard__tile:hover {
	background: var(--subtle-accent);
	border-color: var(--dark-border-color);
	color: var(--text-color);
	text-decoration: none;
}

.stempelwerk-dashboard__tile-label {
	display: flex;
	align-items: center;
	gap: 6px;
	min-height: 1.4em;
	color: var(--text-muted);
	font-size: var(--text-sm);
	font-weight: 600;
	line-height: 1.4;
}

.stempelwerk-dashboard__tile-value {
	display: flex;
	align-items: baseline;
	gap: 4px;
	min-height: 1.3em;
	font-size: var(--text-2xl, 20px);
	font-weight: 600;
	line-height: 1.3;
}

.stempelwerk-dashboard__tile-unit {
	color: var(--text-muted);
	font-size: var(--text-base);
	font-weight: 500;
}

/* Said in the place of a number, but no number. */
.stempelwerk-dashboard__tile[data-status="failed"] .stempelwerk-dashboard__tile-value {
	color: var(--text-muted);
	font-size: var(--text-base);
	line-height: calc(var(--text-2xl, 20px) * 1.3);
}

.stempelwerk-dashboard__tile .stempelwerk-dashboard__below {
	min-height: 1.4em;
}

.stempelwerk-dashboard__shape--label {
	width: 50%;
	height: 12px;
}

.stempelwerk-dashboard__shape--value {
	align-self: center;
	width: 60%;
	height: 18px;
}

.stempelwerk-dashboard__shape--below {
	width: 40%;
	height: 12px;
	margin-top: 2px;
}
</style>
