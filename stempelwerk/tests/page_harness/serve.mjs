// Serves the harness on http://127.0.0.1:8137/ (HARNESS_PORT changes the port) until Ctrl+C, to look at the page in
// a browser: `bun build.mjs && bun serve.mjs`. It serves this folder only, builds nothing and starts no browser.
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const port = Number(process.env.HARNESS_PORT) || 8137;

Bun.serve({
	hostname: "127.0.0.1",
	port,
	async fetch(request) {
		const name = decodeURIComponent(new URL(request.url).pathname).replace(/^\/+/, "") || "index.html";
		const file = path.resolve(HERE, name);
		// Nothing outside this folder, and nothing of the installed tools.
		if (!file.startsWith(HERE + path.sep) || name.startsWith("node_modules")) return new Response("Not found", { status: 404 });
		const body = Bun.file(file);
		return (await body.exists()) ? new Response(body) : new Response("Not found", { status: 404 });
	},
});
console.log(`http://127.0.0.1:${port}/?scenario=ready|no_mark|empty|not_set_up|error|forbidden|loading&theme=light|dark`);
