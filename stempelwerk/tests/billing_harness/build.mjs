// The build check of the billing page: compiles Billing.vue and bundles billing.bundle.js outside a bench with
// esbuild and Vue in the versions Frappe v16.61.0 builds with (its yarn.lock), so a syntax, template or style
// error shows here before a `bench build` would. Then it runs the bundle against a bare window object and checks
// that it defines window.stempelwerk.billing.Page with show(), the interface the page script calls.
// Run with `bun build.mjs`; it writes dist/billing.js, which stays out of the repository.
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { compileScript, compileStyle, compileTemplate, parse } from "vue/compiler-sfc";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PAGE = path.resolve(HERE, "../../public/js/billing");
const OUTFILE = path.join(HERE, "dist", "billing.js");

// Turns each single-file component into a module: the script with its template compiled in, every style block
// checked and bundled as a style sheet. Any error of the compiler fails the build.
const single_file_components = {
	name: "single-file-components",
	setup(builder) {
		const styles = new Map();
		builder.onLoad({ filter: /\.vue$/ }, async (file) => {
			const source = await readFile(file.path, "utf8");
			const id = createHash("sha256").update(file.path).digest("hex").slice(0, 8);
			const { descriptor, errors } = parse(source, { filename: file.path });
			const problems = errors.map(String);
			const script = compileScript(descriptor, { id, inlineTemplate: true });
			const template = compileTemplate({
				source: descriptor.template.content,
				filename: file.path,
				id,
				compilerOptions: { bindingMetadata: script.bindings },
			});
			problems.push(...template.errors.map(String));
			const imports = descriptor.styles.map((style, index) => {
				const compiled = compileStyle({ source: style.content, filename: file.path, id, scoped: style.scoped });
				problems.push(...compiled.errors.map(String));
				const name = `${file.path}?style=${index}`;
				styles.set(name, compiled.code);
				return `import ${JSON.stringify(name)};`;
			});
			if (problems.length) return { errors: problems.map((text) => ({ text })) };
			return { contents: `${imports.join("\n")}\n${script.content}`, loader: "js", resolveDir: path.dirname(file.path) };
		});
		builder.onResolve({ filter: /\?style=\d+$/ }, (found) => ({ path: found.path, namespace: "component-style" }));
		builder.onLoad({ filter: /.*/, namespace: "component-style" }, (file) => ({
			contents: styles.get(file.path),
			loader: "css",
		}));
	},
};

export async function build_page() {
	await build({
		entryPoints: [path.join(PAGE, "billing.bundle.js")],
		outfile: OUTFILE,
		bundle: true,
		format: "iife",
		target: "es2017",
		logLevel: "warning",
		nodePaths: [path.join(HERE, "node_modules")],
		define: {
			__VUE_OPTIONS_API__: "true",
			__VUE_PROD_DEVTOOLS__: "false",
			__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: "false",
			"process.env.NODE_ENV": '"production"',
		},
		plugins: [single_file_components],
	});
	const window = {};
	new Function("window", await readFile(OUTFILE, "utf8"))(window);
	const Page = window.stempelwerk && window.stempelwerk.billing && window.stempelwerk.billing.Page;
	if (typeof Page !== "function" || typeof Page.prototype.show !== "function") {
		throw new Error("the bundle does not define window.stempelwerk.billing.Page with show()");
	}
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	await build_page();
	console.log(`built and checked ${path.relative(process.cwd(), OUTFILE)}`);
}
