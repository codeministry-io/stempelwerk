// The build check of the two pages: compiles every component and bundles import.bundle.js and dashboard.bundle.js
// outside a bench with esbuild and Vue in the versions Frappe v16.61.0 builds with (its yarn.lock), so a syntax, template or style
// error shows here before a `bench build` would. The components' style blocks reach the page as they do in
// Frappe's build (component_styles.js): the bundle's CSS is put in front of its code through frappe.dom.set_style,
// and no stylesheet is left to load. Then it runs the bundle against a bare window and a desk with only
// frappe.dom.set_style, and checks that the bundle hands over every component's styles once and defines
// window.stempelwerk.<import or dashboard>.Page with show(), the interface the page script calls.
// Run with `bun build.mjs`; it writes dist/import.js and dist/dashboard.js, which stay out of the repository.
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { readFile, readdir, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { compileScript, compileStyle, compileTemplate, parse } from "vue/compiler-sfc";
import { has_component_styles, inline_styles, missing_styles, style_import } from "./component_styles.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SOURCES = path.resolve(HERE, "../../public/js");
// The pages, each a folder under public/js with the entry "<name>.bundle.js" and its class under window.stempelwerk.
const PAGES = ["import", "dashboard"];

// Turns each single-file component into a module as esbuild-plugin-vue3 0.3.2 does (its dist/index.js:224-256):
// the script with its template compiled in, every style block imported as "<file>.vue?type=style&index=<n>" and
// compiled, scoped where it says so, and the component's __scopeId set when one of its blocks is scoped. Any error
// of the compiler fails the build. `blocks` collects each compiled block for the check after the build.
// One single-file component as a module, the way esbuild-plugin-vue3 0.3.2 makes it (its dist/index.js:224-256): the
// script with its template compiled in, every style block compiled, scoped where it says so, and the component's
// __scopeId set when one of its blocks is scoped. Answers the module, its compiled styles and every error of the
// compiler.
async function compile_component(file) {
	const source = await readFile(file, "utf8");
	const id = createHash("sha256").update(file).digest("hex").slice(0, 8);
	const { descriptor, errors } = parse(source, { filename: file });
	const problems = errors.map(String);
	const script = compileScript(descriptor, { id, inlineTemplate: true, genDefaultAs: "_sfc_main" });
	const template = compileTemplate({
		source: descriptor.template.content,
		filename: file,
		id,
		scoped: descriptor.styles.some((style) => style.scoped),
		compilerOptions: { bindingMetadata: script.bindings },
	});
	problems.push(...template.errors.map(String));
	const styles = descriptor.styles.map((style, index) => {
		const compiled = compileStyle({ source: style.content, filename: file, id, scoped: style.scoped });
		problems.push(...compiled.errors.map(String));
		return { name: style_import(file, index), css: compiled.code };
	});
	const scope = descriptor.styles.some((style) => style.scoped) ? `_sfc_main.__scopeId = "data-v-${id}";\n` : "";
	const imports = styles.map((style) => `import ${JSON.stringify(style.name)};`);
	return { problems, styles, contents: `${imports.join("\n")}\n${script.content}\n${scope}export default _sfc_main;\n` };
}

// Loads each component the bundle imports, its style blocks as "<file>.vue?type=style&index=<n>". Any error of the
// compiler fails the build. `blocks` collects each compiled block for the check after the build, `seen` each file.
function single_file_components(blocks, seen) {
	return {
		name: "single-file-components",
		setup(builder) {
			const styles = new Map();
			builder.onLoad({ filter: /\.vue$/ }, async (file) => {
				const component = await compile_component(file.path);
				if (component.problems.length) return { errors: component.problems.map((text) => ({ text })) };
				seen.add(file.path);
				component.styles.forEach((style, index) => {
					styles.set(style.name, style.css);
					blocks.push({ name: `${path.relative(SOURCES, file.path)} (style ${index})`, css: style.css });
				});
				return { contents: component.contents, loader: "js", resolveDir: path.dirname(file.path) };
			});
			builder.onResolve({ filter: /\.vue\?type=style&index=\d+$/ }, (found) => ({ path: found.path, namespace: "sfc-style" }));
			builder.onLoad({ filter: /.*/, namespace: "sfc-style" }, (file) => ({ contents: styles.get(file.path), loader: "css" }));
		},
	};
}

// Every component of a page, whether the bundle imports it yet or not.
async function component_files(folder) {
	const names = await readdir(folder, { recursive: true });
	return names.filter((name) => name.endsWith(".vue")).map((name) => path.join(folder, name)).sort();
}

async function build_one(name) {
	const PAGE = path.join(SOURCES, name);
	const OUTFILE = path.join(HERE, "dist", `${name}.js`);
	const CSSFILE = path.join(HERE, "dist", `${name}.css`);
	const blocks = [];
	const seen = new Set();
	const { metafile } = await build({
		entryPoints: [path.join(PAGE, `${name}.bundle.js`)],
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
		plugins: [single_file_components(blocks, seen)],
	});

	// What frappe-vue-style.js does after the build: the bundle with style blocks among its inputs gets its CSS in
	// front of its code, and the CSS file is gone, so nothing but the bundle can bring the styles to the page.
	const output = Object.entries(metafile.outputs).find(([file]) => path.resolve(file) === OUTFILE);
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
	const Page = window.stempelwerk && window.stempelwerk[name] && window.stempelwerk[name].Page;
	if (typeof Page !== "function" || typeof Page.prototype.show !== "function") {
		throw new Error(`the bundle does not define window.stempelwerk.${name}.Page with show()`);
	}
	// A component the bundle does not import yet is compiled on its own, so an error in it shows all the same.
	const files = await component_files(PAGE);
	const apart = files.filter((file) => !seen.has(file));
	for (const file of apart) {
		const { problems } = await compile_component(file);
		if (problems.length) throw new Error(`${path.relative(PAGE, file)} does not compile: ${problems.join("; ")}`);
	}
	return { outfile: OUTFILE, blocks: blocks.length, components: files.length, apart: apart.map((file) => path.relative(PAGE, file)) };
}

// Builds and checks every page, one after the other.
export async function build_page() {
	const built = [];
	for (const name of PAGES) built.push(await build_one(name));
	return built;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	for (const { outfile, blocks, components, apart } of await build_page()) {
		console.log(`built and checked ${path.relative(process.cwd(), outfile)}: ${components} components compiled, ${blocks} style blocks inlined through frappe.dom.set_style`);
		if (apart.length) console.log(`compiled apart, not in the bundle yet: ${apart.join(", ")}`);
	}
}
