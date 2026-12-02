# The harness of the billing page

Checks the billing page (`stempelwerk/public/js/billing/`) without a bench. It is development tooling: the app does
not import it, Frappe does not build it, and the translation guard does not read it.

| File | What it is |
|---|---|
| `*.test.js` | unit tests of the page's modules without the desk: the route (`route.js`), the layout (`layout.js`), the API module (`api.js`), the user's settings (`settings.js`) and the store (`store.js`) |
| `setup.js`, `bunfig.toml` | the stand-in for the desk's `__`, and the test settings: 100 % of lines and functions of the page's modules |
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
