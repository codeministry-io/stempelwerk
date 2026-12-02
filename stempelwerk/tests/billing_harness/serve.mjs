// Serves the harness: index.html under the page's own path, the compiled bundle, the stand-in desk and server, the
// cached desk assets under the desk's own paths and the translations; nothing else. shoot.mjs drives a browser
// against it; run on its own it is the preview for a person's own browser:
//
//   bun build.mjs && bun serve.mjs     serves on http://127.0.0.1:$HARNESS_PORT (default 8137) until interrupted
//
// It builds nothing and starts no browser.
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SCENARIOS } from "./fixtures.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CACHE = path.join(HERE, ".cache");
const TRANSLATIONS = path.resolve(HERE, "../../translations");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json", ".css": "text/css", ".csv": "text/csv", ".woff2": "font/woff2" };
export const DESK_CSS = path.join(CACHE, "assets/frappe/dist/css/desk.bundle.css");
const BUNDLE = path.join(HERE, "dist/billing.js");

export function serve({ port = 0, hostname } = {}) {
	return Bun.serve({
		port,
		...(hostname ? { hostname } : {}),
		async fetch(request) {
			const { pathname } = new URL(request.url);
			// The browser asks for an icon on its own; the desk has one, the harness answers with nothing.
			if (pathname === "/favicon.ico") return new Response(null, { status: 204 });
			let file;
			if (pathname === "/" || pathname.startsWith("/app/")) file = path.join(HERE, "index.html");
			else if (pathname.startsWith("/assets/")) file = path.join(CACHE, pathname);
			else if (pathname === "/translations/de.csv") file = path.join(TRANSLATIONS, "de.csv");
			else if (/^\/(desk\.js|fixtures\.js|fixtures\.json|dist\/billing\.js)$/.test(pathname)) file = path.join(HERE, pathname);
			// fixtures.js takes the reserved route value from the page's own route module, so the two cannot drift;
			// the browser asks for it relative to the harness, two folders up.
			else if (pathname === "/public/js/billing/route.js") file = path.join(HERE, "../../public/js/billing/route.js");
			if (!file || !existsSync(file)) return new Response("not found", { status: 404 });
			return new Response(await readFile(file), { headers: { "content-type": TYPES[path.extname(file)] || "application/octet-stream" } });
		},
	});
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const port = Number(process.env.HARNESS_PORT || 8137);
	const server = serve({ port, hostname: "127.0.0.1" });
	const base = `http://127.0.0.1:${server.port}/`;
	if (!existsSync(BUNDLE)) console.log("dist/billing.js is missing: run `bun build.mjs` first, then reload.");
	if (!existsSync(DESK_CSS)) console.log("The desk stylesheet is not cached, so the page shows without the desk's look: run `bun fetch_desk_css.mjs` (needs docker).");
	console.log(`The billing page: ${base}?scenario=ready&theme=light&lang=de`);
	console.log(`  scenario=${Object.keys(SCENARIOS).join("|")}`);
	console.log("  theme=light|dark   lang=en|de   delay=<ms per answer, default 180>   fail=<method>,…");
	console.log("Ctrl+C stops it.");
}
