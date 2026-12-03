// Fetches the desk's real stylesheet (and every face of the Inter font it names) from Frappe's official image, so
// the harness screenshots show the page in the desk's own look without building a bench. Frappe's CSS is MIT
// licensed but not ours to ship: it is cached under .cache/, which git ignores, and never committed.
//
// The image is pinned by digest; the files are checked against their checksums where they have one, so a changed
// image cannot change the screenshots unnoticed. Needs docker. Run with `bun fetch_desk_css.mjs`.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CACHE } from "./serve.mjs";

// frappe/erpnext:v16.61.0, which carries Frappe v16.61.0 built.
const IMAGE = "frappe/erpnext@sha256:5d7c63b8706465087245f4497f56095672983d0f5d0d0b33737c07d3005d4969";
const BENCH = "/home/frappe/frappe-bench/apps/frappe/frappe/public";

// Where a file lies in the image and where the harness serves it from, the desk's own URL path.
const STYLES = { from: `${BENCH}/dist/css/desk.bundle.*.css`, to: "assets/frappe/dist/css/desk.bundle.css" };
const FONTS = "css/fonts/inter/";
// The image is pinned by digest, which fixes every file in it. A checksum is a second guard for a file that is
// the same on every platform; the stylesheet of another platform's build is taken on the digest.
const CHECKSUMS = { "InterVariable.woff2": "8af7bd5b545567adffb3dfceb5bedb353a522d7bf1b3a2b8af7b6064156babc0" };

// The faces of Inter a stylesheet names, each once, in the order of their names. A browser asks for the face a
// text needs (italic for a value of Kimai, semibold for a filter that is set), so all of them are fetched: a list
// kept by hand misses one, and the browser run then fails on a request without an answer.
export function faces_of(css) {
	const found = css.matchAll(/url\(["']?\/assets\/frappe\/css\/fonts\/inter\/([\w-]+\.woff2)["']?\)/g);
	return [...new Set([...found].map((match) => match[1]))].sort();
}

// The font files to copy for a stylesheet: { from, to, sha256? }.
export function files_for(css) {
	return faces_of(css).map((name) => ({
		from: `${BENCH}/${FONTS}${name}`,
		to: `assets/frappe/${FONTS}${name}`,
		...(CHECKSUMS[name] ? { sha256: CHECKSUMS[name] } : {}),
	}));
}

// The build names the bundle after a hash of its content, and the image of each platform is built on its own, so
// the name differs between them: the file is found by its pattern, and exactly one may match.
function copy_out(pattern) {
	const script = 'set -e; set -- $1; [ "$#" -eq 1 ] && [ -f "$1" ] || { echo "not exactly one file" >&2; exit 1; }; cat "$1"';
	const run = spawnSync("docker", ["run", "--rm", "--entrypoint", "sh", IMAGE, "-c", script, "sh", pattern], {
		maxBuffer: 64 * 1024 * 1024,
	});
	if (run.status !== 0) throw new Error(`docker could not read ${pattern}: ${String(run.stderr).trim()}`);
	return run.stdout;
}

async function keep(file) {
	const bytes = copy_out(file.from);
	const sum = createHash("sha256").update(bytes).digest("hex");
	if (file.sha256 && sum !== file.sha256) throw new Error(`${file.to}: checksum ${sum}, expected ${file.sha256}`);
	console.log(`${file.to}: sha256 ${sum}`);
	const target = path.join(CACHE, file.to);
	await mkdir(path.dirname(target), { recursive: true });
	await writeFile(target, bytes);
	return bytes;
}

export async function fetch_desk_css() {
	const css = await keep(STYLES);
	for (const file of files_for(css.toString("utf-8"))) await keep(file);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	await fetch_desk_css();
	console.log(`cached the desk stylesheet of Frappe v16.61.0 under ${path.relative(process.cwd(), CACHE)}`);
}
