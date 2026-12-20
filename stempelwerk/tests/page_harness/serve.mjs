// Serves the harness: this folder, the desk's stylesheet and fonts from .cache/ under the desk's own paths
// (fetch_desk_css.mjs; while it is not cached the plain stand_in.css answers in its place), the app's German
// translations, its icon sprite and the style of the page as the desk loads them, and index.html for every path of the desk, so the page's own address and its links look as they do
// there. It builds nothing and starts no browser.
//
//   bun build.mjs && bun serve.mjs     http://127.0.0.1:8137/ until Ctrl+C (HARNESS_PORT changes the port)
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const CACHE = path.join(HERE, ".cache");
const STYLES = "assets/frappe/dist/css/desk.bundle.css";
export const DESK_CSS = path.join(CACHE, STYLES);
const TRANSLATIONS = path.resolve(HERE, "../../translations/de.csv");
// The files of the app the desk loads beside the bundle: the sprite named in hooks.py (app_include_icons) and the
// style that lies beside the page script.
const APP_FILES = {
	"translations/de.csv": TRANSLATIONS,
	"assets/stempelwerk/icons/module-icons.svg": path.resolve(HERE, "../../public/icons/module-icons.svg"),
	"page/stempelwerk_import.css": path.resolve(HERE, "../../stempelwerk/page/stempelwerk_import/stempelwerk_import.css"),
	"page/stempelwerk_dashboard.css": path.resolve(HERE, "../../stempelwerk/page/stempelwerk_dashboard/stempelwerk_dashboard.css"),
};
// What of this folder a browser may read: the page of the harness, its scripts and the bundle.
const OWN = /^(index\.html|stand_in\.css|desk\.js|fixtures\.js|dashboard_fixtures\.js|dist\/[\w.-]+)$/;

function file_for(name) {
	if (name === "" || name.startsWith("app/")) return path.join(HERE, "index.html");
	if (Object.hasOwn(APP_FILES, name)) return APP_FILES[name];
	if (name === STYLES && !existsSync(DESK_CSS)) return path.join(HERE, "stand_in.css");
	if (name.startsWith("assets/")) {
		const file = path.resolve(CACHE, name);
		return file.startsWith(CACHE + path.sep) ? file : null;
	}
	return OWN.test(name) ? path.join(HERE, name) : null;
}

export function serve(port = 0) {
	return Bun.serve({
		hostname: "127.0.0.1",
		port,
		async fetch(request) {
			const name = decodeURIComponent(new URL(request.url).pathname).replace(/^\/+/, "");
			const file = file_for(name);
			const body = file ? Bun.file(file) : null;
			return body && (await body.exists()) ? new Response(body) : new Response("Not found", { status: 404 });
		},
	});
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	const server = serve(Number(process.env.HARNESS_PORT) || 8137);
	console.log(`http://127.0.0.1:${server.port}/?scenario=ready&theme=light&lang=de   (${existsSync(DESK_CSS) ? "desk stylesheet" : "stand-in stylesheet"})`);
}
