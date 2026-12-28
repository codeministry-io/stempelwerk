<template>
	<li
		v-if="layout === 'mobile'"
		class="stempelwerk-import__entry"
		:class="{ 'stempelwerk-import__entry--unmapped': row.state === 'unmapped', 'stempelwerk-import__entry--fresh': fresh }"
		:data-key="row.key"
		:tabindex="tabstop ? 0 : -1"
		:data-state="row.state"
	>
		<a class="stempelwerk-import__entry-link" :href="row.href">
			<span class="stempelwerk-import__entry-who">
				<span :class="part_class(row.user)">{{ row.user.text }}</span>
				<span aria-hidden="true"> · </span>
				<span :class="part_class(row.customer)">{{ row.customer.text }}</span>
			</span>
			<span class="stempelwerk-import__entry-duration">{{ row.duration }}</span>
			<span class="stempelwerk-import__entry-chevron" aria-hidden="true">›</span>
		</a>
		<p class="stempelwerk-import__entry-what">
			<i v-if="row.project.from_kimai">{{ row.project.text }} (Kimai)</i>
			<span v-else>{{ row.project.text }}</span>
			<span aria-hidden="true"> · </span>
			<i v-if="row.activity.from_kimai">{{ row.activity.text }} (Kimai)</i>
			<span v-else>{{ row.activity.text }}</span>
			<template v-if="row.company"><span aria-hidden="true"> · </span><span>{{ row.company }}</span></template>
		</p>
		<p class="stempelwerk-import__entry-state">
			<span class="indicator" :class="row.state_tone" aria-hidden="true"></span>
			<span :class="{ 'stempelwerk-import__strong': row.state === 'unmapped' }">{{ row.missing_text || row.state_text }}</span>
			<template v-if="row.mark_text">
				<span aria-hidden="true"> · </span>
				<span :class="{ 'stempelwerk-import__strong': row.mark === 'pending' }">{{ row.mark_text }}</span>
			</template>
			<span v-if="row.stale_text" class="indicator-pill gray">{{ row.stale_text }}</span>
		</p>
		<button v-if="row.can_map" type="button" class="btn btn-default btn-sm stempelwerk-import__entry-map" @click="emit('map', row.key)">{{ __("Map") }}</button>
	</li>

	<div
		v-else-if="layout === 'tablet'"
		role="row"
		class="stempelwerk-import__entry stempelwerk-import__row"
		:class="{ 'stempelwerk-import__entry--unmapped': row.state === 'unmapped', 'stempelwerk-import__entry--fresh': fresh }"
		:data-key="row.key"
		:tabindex="tabstop ? 0 : -1"
		:data-state="row.state"
	>
		<span role="gridcell" class="stempelwerk-import__cell">{{ row.day }}</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<span class="stempelwerk-import__line">
				<span class="stempelwerk-import__strong" :class="part_class(row.customer)">{{ row.customer.text }}</span>
				<span aria-hidden="true"> · </span>
				<span :class="part_class(row.project)">{{ row.project.text }}</span>
			</span>
			<span class="stempelwerk-import__line stempelwerk-import__muted">
				<span :class="part_class(row.activity)">{{ row.activity.text }}</span>
				<span aria-hidden="true"> · </span>
				<span :class="part_class(row.user)">{{ row.user.text }}</span>
				<template v-if="row.company"><span aria-hidden="true"> · </span><span>{{ row.company }}</span></template>
			</span>
			<span v-if="row.can_map" class="stempelwerk-import__entry-missing">
				<span class="stempelwerk-import__line" :title="[row.missing_text, row.kimai_value].filter(Boolean).join(' · ')">
					<span class="stempelwerk-import__strong">{{ row.missing_text }}</span>
					<template v-if="row.kimai_value">
						<span aria-hidden="true"> · </span>
						<span>{{ row.kimai_value }}</span>
					</template>
				</span>
				<button type="button" class="btn btn-default btn-sm stempelwerk-import__entry-map" @click="emit('map', row.key)">{{ __("Map") }}</button>
			</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--numeric">{{ row.duration }}</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<span class="stempelwerk-import__line">
				<span class="indicator" :class="row.state_tone" aria-hidden="true"></span>
				<span :class="{ 'stempelwerk-import__strong': row.state === 'unmapped' }">{{ row.state_text }}</span>
			</span>
			<span v-if="row.mark_text" class="stempelwerk-import__line" :class="row.mark === 'pending' ? 'stempelwerk-import__strong' : 'stempelwerk-import__muted'">{{ row.mark_text }}</span>
			<span v-if="row.stale_text" class="indicator-pill gray">{{ row.stale_text }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell">
			<a class="stempelwerk-import__entry-open" :href="row.href" :aria-label="row.open_label" :title="row.open_label">
				<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.25" aria-hidden="true">
					<path d="M4 1.5h5.5L12.5 4.5v10h-8.5z M9.5 1.5v3h3 M6 8h4.5 M6 10.5h4.5" stroke-linejoin="round" stroke-linecap="round" />
				</svg>
			</a>
		</span>
	</div>

	<div
		v-else
		role="row"
		class="stempelwerk-import__entry stempelwerk-import__row"
		:class="{ 'stempelwerk-import__entry--unmapped': row.state === 'unmapped', 'stempelwerk-import__entry--fresh': fresh }"
		:data-key="row.key"
		:tabindex="tabstop ? 0 : -1"
		:data-state="row.state"
	>
		<span role="gridcell" class="stempelwerk-import__cell">{{ row.day }}</span>
		<span role="gridcell" class="stempelwerk-import__cell" :title="row.user.text">
			<span class="stempelwerk-import__line" :class="part_class(row.user)">{{ row.user.text }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell" :class="{ 'stempelwerk-import__cell--stacked': row.company }">
			<span class="stempelwerk-import__line" :class="{ 'stempelwerk-import__line--pill': row.customer.from_kimai }" :title="row.customer.text">
				<span :class="part_class(row.customer)">{{ row.customer.text }}</span>
				<span v-if="row.customer.from_kimai" class="indicator-pill gray stempelwerk-import__pill">Kimai</span>
			</span>
			<span v-if="row.company" class="stempelwerk-import__line stempelwerk-import__muted" :title="row.company">{{ row.company }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<span class="stempelwerk-import__line" :class="{ 'stempelwerk-import__line--pill': row.project.from_kimai }" :title="row.project.text">
				<span :class="part_class(row.project)">{{ row.project.text }}</span>
				<span v-if="row.project.from_kimai" class="indicator-pill gray stempelwerk-import__pill">Kimai</span>
			</span>
			<span v-if="row.description" class="stempelwerk-import__line stempelwerk-import__muted" :title="row.description">{{ row.description }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell" :title="row.activity.text">
			<span class="stempelwerk-import__line" :class="{ 'stempelwerk-import__line--pill': row.activity.from_kimai }">
				<span :class="part_class(row.activity)">{{ row.activity.text }}</span>
				<span v-if="row.activity.from_kimai" class="indicator-pill gray stempelwerk-import__pill">Kimai</span>
			</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--numeric">{{ row.duration }}</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<span class="stempelwerk-import__line">
				<span class="indicator" :class="row.state_tone" aria-hidden="true"></span>
				<span :class="row.state === 'unmapped' ? 'stempelwerk-import__strong' : 'stempelwerk-import__muted'">{{ row.state_text }}</span>
			</span>
			<span v-if="row.missing_text" class="stempelwerk-import__line stempelwerk-import__muted" :title="row.missing_text">{{ row.missing_text }}</span>
			<span v-if="row.stale_text" class="indicator-pill gray">{{ row.stale_text }}</span>
		</span>
		<span v-if="export_mark" role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<span class="stempelwerk-import__line" :class="row.mark === 'pending' ? 'stempelwerk-import__strong' : 'stempelwerk-import__muted'">{{ row.mark_short }}</span>
			<span v-if="row.mark_hint" class="stempelwerk-import__line stempelwerk-import__muted" :title="row.mark_hint">{{ row.mark_hint }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell stempelwerk-import__cell--stacked">
			<a class="stempelwerk-import__line" :href="row.href" :title="row.open_label">{{ row.timesheet }}</a>
			<span class="stempelwerk-import__line stempelwerk-import__muted">{{ row.kimai }}</span>
		</span>
		<span role="gridcell" class="stempelwerk-import__cell">
			<button v-if="row.can_map" type="button" class="btn btn-default btn-xs stempelwerk-import__entry-map" @click="emit('map', row.key)">{{ __("Map") }}</button>
		</span>
	</div>
</template>

<script setup>
// One imported entry in the list: stacked lines below 768 pixels, a row of the grid with five cells from there
// and with a cell per column from 1200. What it shows is decided in entry_list.js (entry_row); the row has no
// checkbox, no menu and no computed duration. It links to its Timesheet, and for an unmapped entry it offers to
// map, which it only reports with the event `map` and the name of the Timesheet.
// Every text of the server is bound as text, never as markup.
//
// The template has one root in three forms, and no comment between them, which would make it a fragment: below 768
// pixels an item of the day's list, whose first line is the link to the Timesheet and covers the row, the button to
// map lying above it; from 768 pixels a row of the grid with date, entry, duration, state and the link; from 1200
// pixels a row with a cell for every column.
defineProps({
	row: { type: Object, required: true },
	layout: { type: String, default: null },
	export_mark: { type: Boolean, default: true },
	// Whether this entry is the one stop of the Tab key in the list (the roving tabindex of EntryList.vue).
	tabstop: { type: Boolean, default: false },
	// Whether the last fetch brought this entry: it glows once.
	fresh: { type: Boolean, default: false },
});

const emit = defineEmits(["map"]);

// A value of Kimai that has no mapping yet is set apart from the ERPNext documents beside it.
function part_class(part) {
	return part.from_kimai ? "stempelwerk-import__from-kimai" : undefined;
}
</script>

<style>
.stempelwerk-import__entry {
	position: relative;
	min-width: 0;
	border-bottom: 1px solid var(--border-color);
	color: var(--text-color);
}

/* An unmapped entry: an edge of 3 pixels in orange, always beside the text that says what is missing. */
.stempelwerk-import__entry--unmapped {
	box-shadow: inset 3px 0 0 var(--orange-500);
}

/* The focus ring of a row lies inside it, since the list clips what reaches beyond. */
.stempelwerk-import.stempelwerk-import .stempelwerk-import__entry:focus-visible {
	outline-offset: -2px;
}

/* A row a fetch brought glows once for 600 ms (two and a half long durations, zero when motion is reduced). */
.stempelwerk-import__entry--fresh {
	animation: stempelwerk-import-glow calc(var(--stempelwerk-import-duration-long, 240ms) * 2.5) var(--stempelwerk-import-ease, ease-out);
}

@keyframes stempelwerk-import-glow {
	from {
		background: var(--subtle-accent);
	}
}

.stempelwerk-import__strong {
	font-weight: 600;
}

.stempelwerk-import__muted,
.stempelwerk-import__from-kimai {
	color: var(--text-muted);
}

.stempelwerk-import__pill {
	margin-left: 4px;
}

.stempelwerk-import__line {
	display: block;
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

/* A value with a pill at its end: the value is cut, never the pill. */
.stempelwerk-import__line--pill {
	display: flex;
	align-items: center;
}

.stempelwerk-import__line--pill > span:first-child {
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
}

.stempelwerk-import__line--pill > .stempelwerk-import__pill {
	flex: none;
}

/* Below 768 pixels: about 80 pixels for a mapped entry, about 112 for an unmapped one with its button. */
.stempelwerk-import--mobile .stempelwerk-import__entry {
	display: grid;
	grid-template-columns: minmax(0, 1fr) auto;
	align-items: center;
	gap: 4px 8px;
	min-height: 80px;
	padding: 8px 12px 8px 16px;
	list-style: none;
}

/* The link and the line of project and activity take the full width; the state shares its line with the button. */
.stempelwerk-import--mobile .stempelwerk-import__entry > :is(a, .stempelwerk-import__entry-what) {
	grid-column: 1 / -1;
}

.stempelwerk-import__entry-link {
	display: flex;
	align-items: baseline;
	gap: 8px;
	min-width: 0;
	color: var(--text-color);
	font-weight: 600;
	text-decoration: none;
}

/* The first line is the link; its area is the whole row, so a tap anywhere opens the Timesheet. */
.stempelwerk-import__entry-link::after {
	position: absolute;
	inset: 0;
	content: "";
}

.stempelwerk-import__entry-who {
	flex: 1 1 auto;
	min-width: 0;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.stempelwerk-import__entry-duration {
	flex: none;
}

.stempelwerk-import__entry-chevron {
	flex: none;
	color: var(--text-muted);
}

.stempelwerk-import__entry-what,
.stempelwerk-import__entry-state {
	margin: 0;
	overflow-wrap: anywhere;
}

.stempelwerk-import__entry-what {
	color: var(--text-muted);
}

.stempelwerk-import__entry-state {
	font-size: var(--text-sm);
}

.stempelwerk-import__entry-state > .indicator-pill {
	margin-left: 6px;
}

/* The button lies above the link that covers the row, and is never narrower than its text. */
.stempelwerk-import__entry-map {
	position: relative;
	flex: none;
	z-index: 1;
}

/* The date is one line in its column. */
.stempelwerk-import__row > .stempelwerk-import__cell:first-child {
	white-space: nowrap;
}

/* From 768 pixels: the columns are those of the head (EntryList sets the template on the grid). */
.stempelwerk-import__row {
	display: grid;
	grid-template-columns: var(--stempelwerk-import-columns);
	align-items: center;
	column-gap: 12px;
	min-height: 64px;
	padding: 4px 12px;
}

.stempelwerk-import__cell {
	min-width: 0;
}

.stempelwerk-import__cell--stacked {
	display: grid;
	gap: 2px;
}

/* A pill is as wide as its word, also where it stands on a line of its own. */
.stempelwerk-import__cell--stacked > .indicator-pill {
	justify-self: start;
}

.stempelwerk-import__cell--numeric {
	text-align: right;
}

.stempelwerk-import__entry-missing {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	min-width: 0;
}

/* The link to the Timesheet from 768 pixels: a target of 44 × 44 pixels, at least 8 away from the button to map. */
.stempelwerk-import__entry-open {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 44px;
	height: 44px;
	border-radius: var(--border-radius);
	color: var(--text-muted);
}

.stempelwerk-import__entry-open:hover {
	background: var(--subtle-fg);
	color: var(--text-color);
}

/* From 1200 pixels: 52 pixels, two lines; hovering colours the background and nothing else. */
.stempelwerk-import--desktop .stempelwerk-import__row {
	min-height: 52px;
}

.stempelwerk-import--desktop .stempelwerk-import__row:hover {
	background: var(--subtle-fg);
}
</style>
