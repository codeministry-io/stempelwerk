// Fetches the desk's real stylesheet (and the Inter font it names) from Frappe's official image, so the harness
// screenshots show the page in the desk's own look without building a bench. Frappe's CSS is MIT licensed but not
// ours to ship: it is cached under .cache/, which git ignores, and never committed.
//
// The image is pinned by digest; the files are checked against their checksums, so a changed image cannot change
// the screenshots unnoticed. Needs docker. Run with `bun fetch_desk_css.mjs`.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CACHE } from "./serve.mjs";

// frappe/erpnext:v16.61.0, which carries Frappe v16.61.0 built.
const IMAGE = "frappe/erpnext@sha256:5d7c63b8706465087245f4497f56095672983d0f5d0d0b33737c07d3005d4969";
const BENCH = "/home/frappe/frappe-bench/apps/frappe/frappe/public";

// Each file: where it lies in the image, where the harness serves it from (the desk's own URL path), its checksum.
export const FILES = [
	{
		from: `${BENCH}/dist/css/desk.bundle.*.css`,
		to: "assets/frappe/dist/css/desk.bundle.css",
	},
	{
		from: `${BENCH}/css/fonts/inter/InterVariable.woff2`,
		to: "assets/frappe/css/fonts/inter/InterVariable.woff2",
		sha256: "8af7bd5b545567adffb3dfceb5bedb353a522d7bf1b3a2b8af7b6064156babc0",
	},
	// The italic face, for a value of Kimai that still lacks its document; taken on the digest of the image, like
	// the stylesheet.
	{
		from: `${BENCH}/css/fonts/inter/InterVariable-Italic.woff2`,
		to: "assets/frappe/css/fonts/inter/InterVariable-Italic.woff2",
	},
	// The medium weight the desk stylesheet asks for by name, upright and italic; taken on the digest too.
	{
		from: `${BENCH}/css/fonts/inter/Inter-Medium.woff2`,
		to: "assets/frappe/css/fonts/inter/Inter-Medium.woff2",
	},
	{
		from: `${BENCH}/css/fonts/inter/Inter-MediumItalic.woff2`,
		to: "assets/frappe/css/fonts/inter/Inter-MediumItalic.woff2",
	},
];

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

export async function fetch_desk_css() {
	for (const file of FILES) {
		const bytes = copy_out(file.from);
		const sum = createHash("sha256").update(bytes).digest("hex");
		// The image is pinned by digest, which fixes every file in it. The checksum is a second guard for the files
		// that are the same on every platform; the stylesheet of another platform's build is taken on the digest.
		if (file.sha256 && sum !== file.sha256) throw new Error(`${file.to}: checksum ${sum}, expected ${file.sha256}`);
		console.log(`${file.to}: sha256 ${sum}`);
		const target = path.join(CACHE, file.to);
		await mkdir(path.dirname(target), { recursive: true });
		await writeFile(target, bytes);
	}
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	await fetch_desk_css();
	console.log(`cached the desk stylesheet of Frappe v16.61.0 under ${path.relative(process.cwd(), CACHE)}`);
}
