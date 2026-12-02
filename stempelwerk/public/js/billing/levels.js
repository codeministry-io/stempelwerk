// The two levels below 768 pixels (design.md, "Mobile (390)"): the customers, then one customer. The level is not
// state of its own but read from the route: a selected customer is the second level, and "back" clears the
// customer. So the browser's back button and the desk's back gesture move between the levels through the URL,
// and a link or a reload opens the same level. MobileLayout.vue only binds these decisions.

export const LEVELS = ["customers", "customer"];

export function mobile_level(route) {
	return route && route.customer ? "customer" : "customers";
}

// Where the focus goes after the route changed (design.md, "Fokus"): onto the heading of a customer that opened,
// back onto the customer's own row when the person returned to the list, and nowhere for a change within one
// level, which leaves the focus where the person put it.
export function level_focus(before, after) {
	const to = mobile_level(after);
	if (to === "customer") return before.customer === after.customer ? null : { target: "heading" };
	return mobile_level(before) === "customer" ? { target: "customer", key: before.customer } : null;
}

// The direction the new level slides in from: forward into a customer, back to the list, none without a move.
export function level_motion(before, after) {
	if (before.customer === after.customer) return null;
	return after.customer ? "forward" : "back";
}
