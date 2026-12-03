// The desk's `__` returns the translated text with {0}, {1} … filled in. The tests run in English, so the
// stand-in only fills the placeholders, which is all the modules rely on.
globalThis.__ = (text, replacements = []) =>
	text.replace(/\{(\d+)\}/g, (whole, index) => (index in replacements ? String(replacements[index]) : whole));

// Single-file components load in the tests as they do in the build: compiled by Vue's own compiler into a module
// whose setup returns the render function. Their "vue" resolves to the harness's copy, the same instance the
// tests and render.js import, so provide/inject and reactivity work across them.
import { plugin } from "bun";
import { compileScript, parse } from "vue/compiler-sfc";

const VUE = Bun.resolveSync("vue", import.meta.dir);

plugin({
	name: "single-file components",
	setup(builder) {
		builder.onLoad({ filter: /\.vue$/ }, async ({ path }) => {
			const { descriptor, errors } = parse(await Bun.file(path).text(), { filename: path });
			if (errors.length) throw errors[0];
			const script = compileScript(descriptor, { id: "test", inlineTemplate: true });
			return { contents: script.content.replace(/from (["'])vue\1/g, `from ${JSON.stringify(VUE)}`), loader: "js" };
		});
	},
});
