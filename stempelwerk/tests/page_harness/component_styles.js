// How the style blocks of the import overview's components reach the page in Frappe's own build, so the harness can
// deliver them the same way and the build check can fail when one would not arrive.
//
// In `bench build` (frappe/esbuild/esbuild.js at v16.61.0, build_files at :300-303) esbuild-plugin-vue3 0.3.2
// imports each style block as "<file>.vue?type=style&index=<n>" (its dist/index.js:244) and compiles it, scoped
// where the block says so (:367; the component gets its __scopeId at :250). esbuild writes the CSS of a JS entry
// into a file beside it. frappe-vue-style.js then finds every JS bundle with such an input (:107-123), puts
// `frappe.dom.set_style(<css>)` in front of its code (:15-27) and drops the CSS file (:50-63). The page therefore
// asks only for import.bundle.js; frappe.dom.set_style (frappe/public/js/frappe/dom.js:95-115) appends the CSS as
// a <style> element to <head> when the bundle runs.

const STYLE_QUERY = "?type=style&index=";

// The name under which esbuild-plugin-vue3 imports the style block `index` of `file`.
export function style_import(file, index) {
	return `${file}${STYLE_QUERY}${index}`;
}

// As get_files in frappe-vue-style.js (:107-123): only a bundle with a style block among its inputs gets its CSS.
export function has_component_styles(inputs) {
	return Object.keys(inputs || {}).some((input) => input.includes(".vue?type=style"));
}

// As frappe-vue-style.js (:25-26): the CSS as a string literal in a call in front of the bundle's code.
export function inline_styles(js, css) {
	return `frappe.dom.set_style(${JSON.stringify(css)});\n${js}`;
}

// The class names a style sheet defines, to find a component's styles again in the CSS of the bundle.
export function class_names(css) {
	const bare = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/url\([^)]*\)/g, "");
	return [...new Set([...bare.matchAll(/\.(-?[_a-zA-Z][\w-]*)/g)].map((match) => match[1]))];
}

// The style blocks ({ name, css }) with a class missing from `css`: each would leave its component unstyled.
export function missing_styles(blocks, css) {
	const found = new Set(class_names(css));
	return blocks.filter((block) => class_names(block.css).some((name) => !found.has(name))).map((block) => block.name);
}
