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

// frappe/erpnext:v16.61.0, which carries Frappe v16.61.0 built.
const IMAGE = "frappe/erpnext@sha256:5d7c63b8706465087245f4497f56095672983d0f5d0d0b33737c07d3005d4969";
const BENCH = "/home/frappe/frappe-bench/apps/frappe/frappe/public";
const HERE = path.dirname(fileURLToPath(import.meta.url));
export const CACHE = path.join(HERE, ".cache");

// Each file: where it lies in the image, where the harness serves it from (the desk's own URL path), its checksum.
const FILES = [
	{
		from: `${BENCH}/dist/css/desk.bundle.4CQRFNEK.css`,
		to: "assets/frappe/dist/css/desk.bundle.css",
		sha256: "e3d04e50e56ceb694a86b4bd38817bf69e3bef2886a510ba9f4bea1ceb313da4",
	},
	{
		from: `${BENCH}/css/fonts/inter/InterVariable.woff2`,
		to: "assets/frappe/css/fonts/inter/InterVariable.woff2",
		sha256: "8af7bd5b545567adffb3dfceb5bedb353a522d7bf1b3a2b8af7b6064156babc0",
	},
];

function copy_out(file) {
	const run = spawnSync("docker", ["run", "--rm", "--entrypoint", "cat", IMAGE, file], { maxBuffer: 64 * 1024 * 1024 });
	if (run.status !== 0) throw new Error(`docker could not read ${file}: ${String(run.stderr).trim()}`);
	return run.stdout;
}

export async function fetch_desk_css() {
	for (const file of FILES) {
		const bytes = copy_out(file.from);
		const sum = createHash("sha256").update(bytes).digest("hex");
		if (sum !== file.sha256) throw new Error(`${file.to}: checksum ${sum}, expected ${file.sha256}`);
		const target = path.join(CACHE, file.to);
		await mkdir(path.dirname(target), { recursive: true });
		await writeFile(target, bytes);
	}
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	await fetch_desk_css();
	console.log(`cached the desk stylesheet of Frappe v16.61.0 under ${path.relative(process.cwd(), CACHE)}`);
}
