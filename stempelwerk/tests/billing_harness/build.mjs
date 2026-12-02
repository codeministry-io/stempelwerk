// The build check of the billing page: compiles Billing.vue and bundles billing.bundle.js outside a bench with
// esbuild and Vue in the versions Frappe v16.61.0 builds with (its yarn.lock), so a syntax, template or style
// error shows here before a `bench build` would. The components' style blocks reach the page as they do in
// Frappe's build (component_styles.js): the bundle's CSS is put in front of its code through frappe.dom.set_style,
// and no stylesheet is left to load. Then it runs the bundle against a bare window and a desk with only
// frappe.dom.set_style, and checks that the bundle hands over every component's styles once and defines
// window.stempelwerk.billing.Page with show(), the interface the page script calls.
// Run with `bun build.mjs`; it writes dist/billing.js, which stays out of the repository.
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { compileScript, compileStyle, compileTemplate, parse } from "vue/compiler-sfc";
import { has_component_styles, inline_styles, missing_styles, style_import } from "./component_styles.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PAGE = path.resolve(HERE, "../../public/js/billing");
const OUTFILE = path.join(HERE, "dist", "billing.js");
const CSSFILE = path.join(HERE, "dist", "billing.css");

// Turns each single-file component into a module as esbuild-plugin-vue3 0.3.2 does (its dist/index.js:224-256):
// the script with its template compiled in, every style block imported as "<file>.vue?type=style&index=<n>" and
// compiled, scoped where it says so, and the component's __scopeId set when one of its blocks is scoped. Any error
// of the compiler fails the build. `blocks` collects each compiled block for the check after the build.
function single_file_components(blocks) {
	return {
		name: "single-file-components",
		setup(builder) {
			const styles = new Map();
			builder.onLoad({ filter: /\.vue$/ }, async (file) => {
				const source = await readFile(file.path, "utf8");
				const id = createHash("sha256").update(file.path).digest("hex").slice(0, 8);
				const { descriptor, errors } = parse(source, { filename: file.path });
				const problems = errors.map(String);
				const script = compileScript(descriptor, { id, inlineTemplate: true, genDefaultAs: "_sfc_main" });
				const template = compileTemplate({
					source: descriptor.template.content,
					filename: file.path,
					id,
					scoped: descriptor.styles.some((style) => style.scoped),
					compilerOptions: { bindingMetadata: script.bindings },
				});
				problems.push(...template.errors.map(String));
				const imports = descriptor.styles.map((style, index) => {
					const compiled = compileStyle({ source: style.content, filename: file.path, id, scoped: style.scoped });
					problems.push(...compiled.errors.map(String));
					const name = style_import(file.path, index);
					styles.set(name, compiled.code);
					blocks.push({ name: `${path.relative(PAGE, file.path)} (style ${index})`, css: compiled.code });
					return `import ${JSON.stringify(name)};`;
				});
				if (problems.length) return { errors: problems.map((text) => ({ text })) };
				const scope = descriptor.styles.some((style) => style.scoped) ? `_sfc_main.__scopeId = "data-v-${id}";\n` : "";
				return {
					contents: `${imports.join("\n")}\n${script.content}\n${scope}export default _sfc_main;\n`,
					loader: "js",
					resolveDir: path.dirname(file.path),
				};
			});
			builder.onResolve({ filter: /\.vue\?type=style&index=\d+$/ }, (found) => ({ path: found.path, namespace: "sfc-style" }));
			builder.onLoad({ filter: /.*/, namespace: "sfc-style" }, (file) => ({ contents: styles.get(file.path), loader: "css" }));
		},
	};
}

export async function build_page() {
	const blocks = [];
	const { metafile } = await build({
		entryPoints: [path.join(PAGE, "billing.bundle.js")],
		outfile: OUTFILE,
		bundle: true,
		format: "iife",
		target: "es2017",
		logLevel: "warning",
		metafile: true,
		nodePaths: [path.join(HERE, "node_modules")],
		define: {
			__VUE_OPTIONS_API__: "true",
			__VUE_PROD_DEVTOOLS__: "false",
			__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: "false",
			"process.env.NODE_ENV": '"production"',
		},
		plugins: [single_file_components(blocks)],
	});

	// What frappe-vue-style.js does after the build: the bundle with style blocks among its inputs gets its CSS in
	// front of its code, and the CSS file is gone, so nothing but the bundle can bring the styles to the page.
	const output = Object.entries(metafile.outputs).find(([name]) => path.resolve(name) === OUTFILE);
	const js = await readFile(OUTFILE, "utf8");
	let code = js;
	if (blocks.length) {
		if (!output || !has_component_styles(output[1].inputs)) {
			throw new Error("the bundle has no style block among its inputs: Frappe's build would not inline the components' styles");
		}
		const css = await readFile(CSSFILE, "utf8");
		const missing = missing_styles(blocks, css);
		if (missing.length) throw new Error(`these styles do not reach the page: ${missing.join(", ")}`);
		code = inline_styles(js, css);
		await writeFile(OUTFILE, code);
	}
	await rm(CSSFILE, { force: true });

	const window = {};
	const delivered = [];
	const frappe = { dom: { set_style: (text) => delivered.push(text) } };
	new Function("window", "frappe", code)(window, frappe);
	if (blocks.length && (delivered.length !== 1 || missing_styles(blocks, delivered[0]).length)) {
		throw new Error(`the bundle hands the desk ${delivered.length} style sheets instead of one with every component's styles`);
	}
	const Page = window.stempelwerk && window.stempelwerk.billing && window.stempelwerk.billing.Page;
	if (typeof Page !== "function" || typeof Page.prototype.show !== "function") {
		throw new Error("the bundle does not define window.stempelwerk.billing.Page with show()");
	}
	return { blocks: blocks.length };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const { blocks } = await build_page();
	console.log(`built and checked ${path.relative(process.cwd(), OUTFILE)}: ${blocks} style blocks inlined through frappe.dom.set_style`);
}
