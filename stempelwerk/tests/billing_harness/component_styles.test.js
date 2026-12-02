import { describe, expect, test } from "bun:test";
import { class_names, has_component_styles, inline_styles, missing_styles, style_import } from "./component_styles.js";

describe("the components' styles as Frappe's build delivers them", () => {
	test("a style block is imported under the name esbuild-plugin-vue3 gives it", () => {
		expect(style_import("/app/Billing.vue", 0)).toBe("/app/Billing.vue?type=style&index=0");
	});

	test("a bundle carries component styles only when one of its inputs is a style block", () => {
		expect(has_component_styles({ "sfc-style:/app/Billing.vue?type=style&index=0": {}, "/app/store.js": {} })).toBe(true);
		expect(has_component_styles({ "/app/store.js": {}, "sfc-script:/app/Billing.vue?type=script": {} })).toBe(false);
		expect(has_component_styles(undefined)).toBe(false);
	});

	test("the CSS goes in front of the bundle through frappe.dom.set_style, quoted as a string", () => {
		expect(inline_styles("(()=>{})();", '.a { content: "x"; }\n')).toBe(
			'frappe.dom.set_style(".a { content: \\"x\\"; }\\n");\n(()=>{})();'
		);
	});

	test("the class names of a style block, without comments, urls or numbers", () => {
		const css = "/* .not-this */ .one, .two:focus-visible > .three { background: url(icon.svg); opacity: 0.5; } .one {}";
		expect(class_names(css)).toEqual(["one", "two", "three"]);
	});

	test("a block whose classes are not all in the delivered CSS is named", () => {
		const blocks = [
			{ name: "A.vue", css: ".a-root { color: var(--text-color); }" },
			{ name: "B.vue", css: ".b-root { gap: 8px; } .b-item {}" },
		];
		expect(missing_styles(blocks, ".a-root{color:var(--text-color)} .b-root{gap:8px}")).toEqual(["B.vue"]);
		expect(missing_styles(blocks, ".a-root{} .b-root{} .b-item{}")).toEqual([]);
	});
});
