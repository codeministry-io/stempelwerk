# The harness of the two pages

Checks the pages "Import overview" (`stempelwerk/public/js/import/`) and "Dashboard"
(`stempelwerk/public/js/dashboard/`) without a bench. It is development tooling: the
app does not import it, Frappe does not build it, and the translation guard does not read it.

| File | What it is |
|---|---|
| `contract.json` | a copy of `stempelwerk.api_contract.describe()`: the methods, their arguments, the keys of their answers and every closed list of codes. The tests here hold the page to it; `stempelwerk/tests/test_page_harness.py` holds it to the contract |
| `*.test.js` of the page's modules | unit tests without the desk: the route (`route.js`), the store (`store.js`), the API module (`api.js`), the layouts (`layout.js`), the motion (`motion.js`) and the decisions of each component in the plain module beside it |
| `*components.test.js`, `render.js` | each component rendered to HTML with Vue's server renderer and a stand-in store, in the states that matter, with assertions on roles, labels and texts; clicks, keys, focus and the desk's own controls are checked in a browser |
| `settings_form.js`, `settings_form.test.js`, `connection_form.test.js` | not a page: the form script of the Kimai Connection (`kimai_connection.js`) run on a stand-in for `frappe`, `document` and the dialogs of the desk, and the tests of what its dialog of the reconciliation shows of a plan, asks the server and does with an answer that comes late, and of the choice of the Kimai customers and the move to a new address. No browser is involved |
| `release.test.js`, `release_record.test.js` | the scripts in the lists and forms of Customer, Project and Activity Type (`stempelwerk/public/js/release/`): the dialogs that release records and take a release back, the result that stays, and the section on a record |
| `fixtures.js` | invented example answers in the shapes of `contract.json`, for the tests and the stand-in desk, with no, one and three connections |
| `dashboard*.test.js`, `dashboard_fixtures.js` | the same for the dashboard: its decisions (`dashboard.js`), its store, its menu, its components drawn from the real store, and its example answers and scenarios |
| `setup.js`, `bunfig.toml` | the stand-in for the desk's `__`, the loader that compiles the `.vue` files with Vue's own compiler, and the test settings: 100 % of lines and functions of the page's modules (the components themselves are rendered, not counted) |
| `build.mjs`, `component_styles.js` | the build check: compiles every component reachable from `Import.vue` and bundles `import.bundle.js` into `dist/import.js`, and `dashboard.bundle.js` into `dist/dashboard.js`, the way Frappe's build does, then checks that the bundle hands the desk every component's styles and defines `window.stempelwerk.import.Page` with `show()` |
| `index.html`, `desk.js`, `serve.mjs`, `stand_in.css` | the page in a real browser without a bench: the compiled bundle on a stand-in desk (`frappe.call` answering from the scenarios of `fixtures.js` and keeping what a mapping and a fetch change, each for its company, `frappe.realtime`, `frappe.model.can_read`, the Date control with its calendar for the scenario `period_desk` alone, `__` with the app's own German rows, the page object with its title, its brand mark and its menu, the desk's routing of links) inside the frame of a desk page, whose head is drawn with the app's own icon sprite and the style beside the page script. `?scenario=` one of `SCENARIOS`, `?theme=light\|dark`, `?lang=en\|de`, `?delay=`. The stylesheet is the desk's own once `fetch_desk_css.mjs` has cached it, else the plain `stand_in.css` |
| `shoot.mjs`, `fetch_desk_css.mjs` | the browser run: every scenario at 390, 820 and 1440 pixels in the light and the dark theme as screenshots under `shots/`, and the keyboard walks (the whole page, the period picker, a list of two pages, the company with the rows of its connections) at each width in both themes as `shots/keyboard.md`; `fetch_desk_css.mjs` reads the desk's real stylesheet and every face of its font the stylesheet names out of the official image, pinned by digest, into `.cache/` (needs docker; neither folder is committed) |
| `dashboard_shoot.mjs` | the part of the browser run for the dashboard, called by `shoot.mjs`: every scenario at the three widths in both themes, a window of 1280 x 800 in which the filled page must not scroll, with one connection and with six, the address behind each tile, the choice of the company, the first fetch and the Tab key |
| `frame_checks.mjs`, `period_checks.mjs` | what the browser run measures of the margin, the columns and the fetch status in the frame of the desk's page, and of the cells of the period picker. The scenarios that show the list are looked at in 1200 pixels as well, the narrowest width with ten columns |
| `package.json`, `bun.lock` | playwright-core, which drives the Chromium of the machine and downloads none, and esbuild and Vue, pinned to the versions Frappe v16.61.0 builds with (its `yarn.lock`: esbuild 0.14.54, Vue 3.5.43); updated by hand when Frappe's change |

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

The browser run needs a Chromium on the machine, named by `CHROMIUM`:

```bash
bun fetch_desk_css.mjs                          # once: the desk's stylesheet into .cache/ (needs docker)
CHROMIUM=/usr/bin/google-chrome bun shoot.mjs   # screenshots and the keyboard walk into shots/
bun shoot.mjs --check                           # the checks alone: no screenshots, no desk stylesheet needed
bun shoot.mjs --stand-in                        # screenshots with stand_in.css, named *.stand-in.png
```

Every mode fails on a console error, a failed request, horizontal overflow at 390 pixels, a touch target under 44
pixels below 1200, a flaw of the look the script measures (a dot that is not round, a pill cut by its cell, a fetch
status of more than two lines, a date over two lines, a line cut without a title that says it whole, a margin or a column that
does not fit, a month of the picker that is cut), or a step of
the keyboard walk that does not land where it should with a focus ring that stands out from its ground, 3:1 at
least. CI runs it in the job "Import overview in a browser" of `.github/workflows/app.yml` and keeps `shots/`.

The Python side runs without a bench and without bun, from the root of the repository:

```bash
.venv/bin/python -m pytest stempelwerk/tests/test_page_harness.py
```

When the contract changes, write the copy again and let the tests say what the page has to follow:

```bash
.venv/bin/python -c "import json; from stempelwerk import api_contract; print(json.dumps(api_contract.describe(), indent='\t', ensure_ascii=False))" > stempelwerk/tests/page_harness/contract.json
```
