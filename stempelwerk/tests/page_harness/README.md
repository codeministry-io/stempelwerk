# The harness of the import overview

Checks the page "Import overview" (`stempelwerk/public/js/import/`) without a bench. It is development tooling: the
app does not import it, Frappe does not build it, and the translation guard does not read it.

| File | What it is |
|---|---|
| `contract.json` | a copy of `stempelwerk.api_contract.describe()`: the methods, their arguments, the keys of their answers and every closed list of codes. The tests here hold the page to it; `stempelwerk/tests/test_page_harness.py` holds it to the contract |
| `*.test.js` of the page's modules | unit tests without the desk: the route (`route.js`), the store (`store.js`), the API module (`api.js`), the layouts (`layout.js`), the motion (`motion.js`) and the decisions of each component in the plain module beside it |
| `*components.test.js`, `render.js` | each component rendered to HTML with Vue's server renderer and a stand-in store, in the states that matter, with assertions on roles, labels and texts; clicks, keys, focus and the desk's own controls are checked in a browser |
| `fixtures.js` | invented example answers in the shapes of `contract.json`, for the tests and the stand-in desk |
| `setup.js`, `bunfig.toml` | the stand-in for the desk's `__`, the loader that compiles the `.vue` files with Vue's own compiler, and the test settings: 100 % of lines and functions of the page's modules (the components themselves are rendered, not counted) |
| `build.mjs`, `component_styles.js` | the build check: compiles every component reachable from `Import.vue` and bundles `import.bundle.js` into `dist/import.js` the way Frappe's build does, then checks that the bundle hands the desk every component's styles and defines `window.stempelwerk.import.Page` with `show()` |
| `index.html`, `desk.js`, `serve.mjs` | the page in a real browser without a bench: the compiled bundle on a stand-in desk (`frappe.call` answering from `fixtures.js`, `frappe.realtime`, `__`, the day of the site) with a plain stand-in for the desk's custom properties and classes, not Frappe's stylesheet. `?scenario=ready\|no_mark\|empty\|not_set_up\|error\|forbidden\|loading`, `?theme=light\|dark`, `?delay=`, `?width=` |
| `package.json`, `bun.lock` | esbuild and Vue, pinned to the versions Frappe v16.61.0 builds with (its `yarn.lock`: esbuild 0.14.54, Vue 3.5.43); updated by hand when Frappe's change |

## Running it

With [bun](https://bun.sh) 1.4.4:

```bash
cd stempelwerk/tests/page_harness
bun install --frozen-lockfile
bun test           # the unit tests, with coverage
bun build.mjs      # the build check
```

To look at the page in your own browser: `bun build.mjs && bun serve.mjs` serves the harness on
`http://127.0.0.1:8137/` (`HARNESS_PORT` changes the port) until Ctrl+C; it builds nothing and starts no browser.

The Python side runs without a bench and without bun, from the root of the repository:

```bash
.venv/bin/python -m pytest stempelwerk/tests/test_page_harness.py
```

When the contract changes, write the copy again and let the tests say what the page has to follow:

```bash
.venv/bin/python -c "import json; from stempelwerk import api_contract; print(json.dumps(api_contract.describe(), indent='\t', ensure_ascii=False))" > stempelwerk/tests/page_harness/contract.json
```
