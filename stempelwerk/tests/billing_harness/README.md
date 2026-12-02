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
| `package.json`, `bun.lock` | esbuild and Vue, pinned to the versions Frappe v16.61.0 builds with (its `yarn.lock`: esbuild 0.14.54, Vue 3.5.43); updated by hand when Frappe's change |

## Running it

With [bun](https://bun.sh):

```bash
cd stempelwerk/tests/billing_harness
bun install --frozen-lockfile
bun test           # the unit tests, with coverage
bun build.mjs      # the build check
```

The Python side of the same contract runs without a bench and without bun, from the root of the repository:

```bash
.venv/bin/python -m pytest stempelwerk/tests/test_billing_page_contract.py
```

It holds the API module to `stempelwerk/api_contract.py`, checks that every text of the page has its German row, that
the page uses only the desk's custom properties and no colour or browser storage of its own, and that the tools here
stay pinned.
