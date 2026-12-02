# The harness of the billing page

Checks the billing page (`stempelwerk/public/js/billing/`) without a bench. It is development tooling: the app does
not import it, Frappe does not build it, and the translation guard does not read it.

| File | What it is |
|---|---|
| `*.test.js` | unit tests of the page's modules without the desk: the route (`route.js`), the layout (`layout.js`), the API module (`api.js`), the user's settings (`settings.js`) and the store (`store.js`) |
| `*.test.js` of the components' modules | the decisions of each component without a DOM: `format.js`, `motion.js`, `period_picker.js`, `date_control.js` (with a stand-in desk), `fetch_status.js`, `customer_list.js` |
| `*.test.js` of the layouts' modules | the arrangement without a DOM: the two levels below 768 pixels (`levels.js`), the tabs below 1200 (`tabs.js`), the splitters of the three columns and the saving of their widths (`splitter.js`), the key figures (`kpi.js`) |
| `layouts.test.js` | the three layouts under `layouts/` rendered with a marker for each region, so a test sees which regions a layout shows in a state and with which roles |
| `components.test.js`, `render.js` | each component rendered to HTML with Vue's server renderer and a stand-in store, in the states that matter, with assertions on roles, labels and texts; clicks, keys, focus and the desk's own controls are checked in a browser |
| `setup.js`, `bunfig.toml` | the stand-in for the desk's `__`, the loader that compiles the `.vue` files with Vue's own compiler, and the test settings: 100 % of lines and functions of the page's modules (the components themselves are rendered, not counted) |
| `build.mjs` | the build check: compiles `Billing.vue` and bundles `billing.bundle.js` into `dist/billing.js`, then checks that the bundle defines `window.stempelwerk.billing.Page` with `show()` |
| `package.json`, `bun.lock` | esbuild and Vue, pinned to the versions Frappe v16.61.0 builds with (its `yarn.lock`: esbuild 0.14.54, Vue 3.5.43); updated by hand when Frappe's change; and playwright-core, pinned exactly, which drives a Chromium already on the machine and downloads none |
| `index.html`, `desk.js` | the page in a real browser without a bench: the compiled bundle on a stand-in desk (`frappe.call`, `frappe.realtime`, `__` with the German rows of `de.csv`, user settings in memory, the Date and Link controls as plain inputs); a use of `frappe` the stand-in does not know fails loudly. `?scenario=`, `?theme=light\|dark`, `?lang=de`, `?delay=`, `?fail=method,…` |
| `fixtures.js`, `fixtures.json` | the stand-in server and its invented example data, built by `stempelwerk/tests/billing_fixtures.py` with the app's own serialisers; `stempelwerk/tests/test_billing_fixtures.py` holds the file to them. Scenarios: ready, loading, empty, not_set_up, error, forbidden, unassigned, batch_running, batch_errors, draft_created, stale_entries |
| `fetch_desk_css.mjs` | copies the desk's stylesheet and the Inter font out of Frappe's official image (pinned by digest, checked by checksum) into `.cache/`, which git ignores: Frappe's CSS is not ours to ship |
| `shoot.mjs` | screenshots of every scenario at 390, 820 and 1440 pixels in the light and the dark theme into `shots/`, a keyboard-only walk-through logged to `shots/keyboard.md`, and the checks for horizontal overflow and touch targets at 390 and for console errors; `--check` runs the checks without screenshots or the desk stylesheet, for CI (needs a Chromium on the runner: `CHROMIUM=…`, or `CHROMIUM_CDP=…` for one that runs elsewhere) |

## Running it

With [bun](https://bun.sh):

```bash
cd stempelwerk/tests/billing_harness
bun install --frozen-lockfile
bun test           # the unit tests, with coverage
bun build.mjs      # the build check
```

To look at the page in your own browser: `bun build.mjs && bun serve.mjs` serves the harness on
`http://127.0.0.1:8137/` (`HARNESS_PORT` changes the port) until Ctrl+C and prints the `scenario`, `theme` and `lang`
parameters; it builds nothing and starts no browser, and without `bun fetch_desk_css.mjs` the desk's look is missing.

The Python side of the same contract runs without a bench and without bun, from the root of the repository:

```bash
.venv/bin/python -m pytest stempelwerk/tests/test_billing_page_contract.py
```

It holds the API module to `stempelwerk/api_contract.py`, checks that every text of the page has its German row, that
the page uses only the desk's custom properties and no colour or browser storage of its own, and that the tools here
stay pinned.
