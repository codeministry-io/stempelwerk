import { describe, expect, test } from "bun:test";
import {
	DURATIONS,
	EASING,
	REDUCED_MOTION_QUERY,
	duration,
	motion_properties,
	reduced_motion,
	watch_reduced_motion,
} from "../../public/js/billing/motion.js";

// A stand-in for window.matchMedia: answers the query with `matches` and lets the test change it.
function media(matches) {
	const listeners = new Set();
	const list = {
		matches,
		addEventListener: (type, listener) => type === "change" && listeners.add(listener),
		removeEventListener: (type, listener) => type === "change" && listeners.delete(listener),
	};
	const match_media = (query) => (query === REDUCED_MOTION_QUERY ? list : { matches: false });
	match_media.change = (next) => {
		list.matches = next;
		for (const listener of listeners) listener({ matches: next });
	};
	match_media.listeners = listeners;
	return match_media;
}

describe("the shared values", () => {
	test("three durations and one easing, shared by every component", () => {
		expect(DURATIONS).toEqual({ short: 120, medium: 180, long: 240 });
		expect(EASING).toBe("cubic-bezier(0.2, 0, 0, 1)");
		expect(Object.isFrozen(DURATIONS)).toBe(true);
	});

	test("as custom properties of the page's root, all durations zero when motion is reduced", () => {
		expect(motion_properties(false)).toEqual({
			"--stempelwerk-billing-ease": EASING,
			"--stempelwerk-billing-duration-short": "120ms",
			"--stempelwerk-billing-duration-medium": "180ms",
			"--stempelwerk-billing-duration-long": "240ms",
		});
		expect(motion_properties(true)).toMatchObject({
			"--stempelwerk-billing-duration-short": "0ms",
			"--stempelwerk-billing-duration-medium": "0ms",
			"--stempelwerk-billing-duration-long": "0ms",
		});
	});

	test("a duration in milliseconds, zero when reduced, zero for a name that does not exist", () => {
		expect(duration("long", false)).toBe(240);
		expect(duration("long", true)).toBe(0);
		expect(duration("slow", false)).toBe(0);
	});
});

describe("reduced motion", () => {
	test("follows the media query", () => {
		expect(reduced_motion(media(true))).toBe(true);
		expect(reduced_motion(media(false))).toBe(false);
	});

	test("without matchMedia, or when it fails, motion is not reduced", () => {
		expect(reduced_motion(undefined)).toBe(false);
		expect(
			reduced_motion(() => {
				throw new Error("no media");
			})
		).toBe(false);
	});

	test("watching tells the current value at once and every change until stopped", () => {
		const match_media = media(false);
		const seen = [];
		const stop = watch_reduced_motion((value) => seen.push(value), match_media);
		match_media.change(true);
		stop();
		match_media.change(false);
		expect(seen).toEqual([false, true]);
		expect(match_media.listeners.size).toBe(0);
	});

	test("watching without matchMedia or without change events tells the value once", () => {
		const seen = [];
		watch_reduced_motion((value) => seen.push(value), undefined)();
		watch_reduced_motion((value) => seen.push(value), () => ({ matches: true }))();
		expect(seen).toEqual([false, true]);
	});
});
