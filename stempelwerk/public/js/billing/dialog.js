// The focus trap of the page's sheets and dialogs: Tab and Shift+Tab stay inside, wrapping at either end, so a
// modal sheet is never left by the keyboard without closing it (design.md, "Fokus"). The component finds the
// focusable elements with FOCUSABLE and moves the focus to the index this answers.

export const FOCUSABLE =
	'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// The index Tab (or Shift+Tab, `backwards`) moves to from `index` among `count` elements; -1 is outside them.
export function trap_index(index, count, backwards) {
	if (!count) return null;
	if (backwards) return index <= 0 ? count - 1 : index - 1;
	return (index + 1) % count;
}
