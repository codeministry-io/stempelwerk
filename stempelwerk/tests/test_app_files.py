"""The logo, the module icon and the menu of the app, read from the files without a bench and without frappe.

The icon is a sprite that the desk inserts into every page (`app_include_icons` in hooks.py, read by
frappe/www/desk.py) and draws by name: `frappe.utils.icon(name)` in frappe/public/js/frappe/utils/utils.js
becomes `<use href="#icon-NAME">`. The workspace, the sidebar and the entry on the rail of the desk name that icon,
so this module checks that each name has its symbol, that the drawings are those of the design, and that the files
carry nothing the desk would have to trust: no script, no raster image, no reference to another document.

The documents are checked against their DocTypes as Frappe 16 defines them at the tag v16.61.0
(frappe/desk/doctype/{workspace,sidebar,sidebar_item,dock,dock_item}), and against the place Frappe imports them
from: a Workspace and a Sidebar from the folder of their module, the Dock from the folder of the app
(IMPORTABLE_DOCTYPES and APP_ROOTED_DOCTYPES in frappe/model/sync.py)."""

import json
import re
from pathlib import Path
from xml.etree import ElementTree

import pytest

from stempelwerk import api_contract, hooks

APP = Path(__file__).resolve().parents[1]
NAME = "stempelwerk"
MODULE = "Stempelwerk"
MODULE_FOLDER = APP / "stempelwerk"
SPRITE = APP / "public" / "icons" / "module-icons.svg"
LOGO = APP / "public" / "images" / "stempelwerk-logo.svg"
WORKSPACE = MODULE_FOLDER / "workspace" / "stempelwerk" / "stempelwerk.json"
SIDEBAR = MODULE_FOLDER / "sidebar" / "stempelwerk" / "stempelwerk.json"
DOCK = APP / "dock" / "stempelwerk" / "stempelwerk.json"
# Frappe serves the public folder of an app under this path.
ASSETS = f"/assets/{NAME}/"
SVG_NAMESPACE = "http://www.w3.org/2000/svg"
SVG = f"{{{SVG_NAMESPACE}}}"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
SHAPES = {f"{SVG}{tag}" for tag in ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")}
# What a drawing of flat shapes never needs, and what would run code, fetch something or paint a fixed colour.
FORBIDDEN = {
	f"{SVG}{tag}"
	for tag in (
		"script",
		"image",
		"foreignObject",
		"use",
		"a",
		"linearGradient",
		"radialGradient",
		"pattern",
		"filter",
		"mask",
		"font",
		"font-face",
		"iframe",
		"audio",
		"video",
	)
}
LIVE_TEXT = {f"{SVG}{tag}" for tag in ("text", "tspan", "textPath")}
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
# The two colours of the logo: violet on a light ground, a lighter violet on a dark one.
LIGHT = "#4B3BC4"
DARK = "#9D8CFF"

# Every document of a DocType carries these besides its fields.
DOCUMENT_KEYS = {"doctype", "name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"}
# The fields of the DocTypes at v16.61.0, the layout fields left out because they hold no value.
WORKSPACE_FIELDS = {
	"label",
	"charts",
	"shortcuts",
	"restrict_to_domain",
	"module",
	"for_user",
	"hide_custom",
	"icon",
	"links",
	"public",
	"title",
	"parent_page",
	"content",
	"sequence_id",
	"roles",
	"quick_lists",
	"is_hidden",
	"number_cards",
	"custom_blocks",
	"indicator_color",
	"type",
	"link_type",
	"link_to",
	"external_link",
	"standard",
	"module_onboarding",
}
WORKSPACE_REQUIRED = {"label", "module", "title", "type"}
SIDEBAR_FIELDS = {"module", "title", "header_icon", "app", "items", "standard", "merged_from"}
SIDEBAR_ITEM_FIELDS = {
	"type",
	"label",
	"link_type",
	"link_to",
	"route",
	"icon",
	"child",
	"indent",
	"collapsible",
	"keep_closed",
	"url",
	"show_arrow",
	"filters",
	"route_options",
	"navigate_to_tab",
	"open_in_new_tab",
	"is_default_module",
	"hidden",
	"added",
	"key",
}
SIDEBAR_LINK_TYPES = {"DocType", "Page", "Report", "Workspace", "Dashboard", "URL"}
DOCK_FIELDS = {"app", "user", "standard", "mount_on", "items"}
DOCK_ITEM_FIELDS = {"link_type", "link_to", "url", "icon", "title", "added", "hidden"}


# The drawings of the logo, built from its geometry: the card as specified, the
# punches as circles or squares, the total bar as a bar whose radius is half its height.


def number(value: float) -> str:
	return f"{value:g}"


def circle(cx: float, cy: float, r: float) -> str:
	"""Two half arcs from the left point of the circle round to it again."""
	left, right, y = number(cx - r), number(cx + r), number(cy)
	return f"M{left} {y}A{number(r)} {number(r)} 0 1 0 {right} {y}A{number(r)} {number(r)} 0 1 0 {left} {y}Z"


def square(x: float, y: float, size: float) -> str:
	return f"M{number(x)} {number(y)}H{number(x + size)}V{number(y + size)}H{number(x)}Z"


def bar(x: float, y: float, width: float, height: float, radius: float) -> str:
	"""A bar with round ends, which is what a radius of half the height makes of a rounded rectangle."""
	assert radius * 2 == height, "the drawing has straight sides only at radius height / 2"
	start, end, r = number(x + radius), number(x + width - radius), number(radius)
	return (
		f"M{start} {number(y)}H{end}A{r} {r} 0 0 1 {end} {number(y + height)}"
		f"H{start}A{r} {r} 0 0 1 {start} {number(y)}Z"
	)


# The total bar turns up at its right end in a short tick, so the card smiles: the bar of the design with a stub
# two units wide (one on the 16 grid) that rises above its right end.
SMILE_24 = "M9 14H14.5V13A1 1 0 0 1 16.5 13V15.5A1.5 1.5 0 0 1 15 17H9A1.5 1.5 0 0 1 9 14Z"
SMILE_16 = "M6 9H9V8H11V10A1 1 0 0 1 10 11H6A1 1 0 0 1 6 9Z"

MARK_24 = " ".join(
	(
		"M6 2H15L20 7V20A2 2 0 0 1 18 22H6A2 2 0 0 1 4 20V4A2 2 0 0 1 6 2Z",
		circle(9, 9, 1.5),
		circle(13, 9, 1.5),
		SMILE_24,
	)
)
ICON_16 = " ".join(
	(
		"M4 1H10L14 5V13A2 2 0 0 1 12 15H4A2 2 0 0 1 2 13V3A2 2 0 0 1 4 1Z",
		square(5, 5, 2),
		square(8, 5, 2),
		SMILE_16,
	)
)
SYMBOLS = {
	"icon-stempelwerk": ("0 0 16 16", ICON_16),
	"icon-stempelwerk-lg": ("0 0 24 24", MARK_24),
}


def commands(path_data: str) -> list[str | float]:
	"""The commands and numbers of path data, so that two spellings of the same drawing compare equal."""
	tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", path_data)
	assert "".join(tokens) == re.sub(r"[\s,]+", "", path_data), f"unreadable path data: {path_data!r}"
	return [token if token.isalpha() else float(token) for token in tokens]


def parse(path: Path) -> ElementTree.Element:
	return ElementTree.parse(path).getroot()


def read_json(path: Path) -> dict:
	return json.loads(path.read_text(encoding="utf-8"))


def symbols() -> dict[str, ElementTree.Element]:
	return {symbol.get("id"): symbol for symbol in parse(SPRITE).iter(f"{SVG}symbol")}


def included_symbols() -> set[str]:
	"""The symbols of every sprite the app gives the desk through app_include_icons."""
	return {
		symbol.get("id")
		for url in hooks.app_include_icons
		for symbol in parse(APP / "public" / url.removeprefix(ASSETS)).iter(f"{SVG}symbol")
	}


def symbol_of(icon: str) -> str:
	"""The symbol the desk draws for an icon name (frappe.utils.icon)."""
	return icon if icon.startswith("es-") else f"icon-{icon}"


def test_the_drawings_of_the_design_are_what_the_helpers_build():
	# The helpers must spell the geometry of the logo as path data, or every comparison below proves nothing.
	assert circle(9, 9, 1.5) == "M7.5 9A1.5 1.5 0 1 0 10.5 9A1.5 1.5 0 1 0 7.5 9Z"
	assert square(5, 5, 2) == "M5 5H7V7H5Z"
	assert bar(5, 9, 6, 2, 1) == "M6 9H10A1 1 0 0 1 10 11H6A1 1 0 0 1 6 9Z"
	assert commands("M6 2H15 L20,7") == ["M", 6.0, 2.0, "H", 15.0, "L", 20.0, 7.0]


# Both drawings


@pytest.mark.parametrize("path", [SPRITE, LOGO], ids=["sprite", "logo"])
def test_is_svg_and_nothing_the_desk_would_have_to_trust(path):
	root = parse(path)
	assert root.tag == f"{SVG}svg"
	elements = list(root.iter())
	assert [element.tag for element in elements if element.tag in FORBIDDEN | LIVE_TEXT] == []
	for element in elements:
		for attribute, value in element.attrib.items():
			assert not attribute.lower().startswith("on"), (element.tag, attribute)
			# A reference leaves the document unless it names an element of the same file.
			if attribute in {"href", XLINK_HREF}:
				assert value.startswith("#"), (element.tag, value)
			assert "url(" not in value, (element.tag, attribute, value)
	# No address other than the one that names the SVG namespace.
	text = path.read_text(encoding="utf-8").replace(SVG_NAMESPACE, "")
	assert re.findall(r"(?:https?|ftp|data|javascript):", text, re.IGNORECASE) == []
	assert "@import" not in text


@pytest.mark.parametrize("path", [SPRITE, LOGO], ids=["sprite", "logo"])
def test_every_shape_fills_with_the_colour_of_its_surface_and_draws_no_stroke(path):
	root = parse(path)
	shapes = [element for element in root.iter() if element.tag in SHAPES]
	assert shapes
	for shape in shapes:
		# A shape without a fill of its own takes the one of the svg element.
		assert shape.get("fill", root.get("fill")) == "currentColor", shape.attrib
		assert shape.get("stroke") in {None, "none"}, shape.attrib
		assert shape.get("style") is None, shape.attrib
	for element in root.iter():
		if element.tag == f"{SVG}style":
			continue
		for attribute in ("fill", "stroke", "color", "stop-color", "style"):
			value = element.get(attribute) or ""
			assert not COLOUR.search(value), (element.tag, attribute, value)
		assert element.get("stroke") in {None, "none"}, (element.tag, element.get("stroke"))


# The sprite of the module icon


def test_the_sprite_holds_exactly_the_two_symbols_of_the_icon_with_their_grids():
	found = symbols()
	assert sorted(found) == sorted(SYMBOLS)
	for name, (view_box, _drawing) in SYMBOLS.items():
		assert found[name].get("viewBox") == view_box
		# Frappe's .icon class strokes every icon; the symbol turns that off so the punches stay open.
		assert found[name].get("stroke") == "none"
	# The sprite is inserted into the page; it must not show by itself or be read out.
	root = parse(SPRITE)
	assert root.get("id") == "stempelwerk-module-symbols"
	assert root.get("aria-hidden") == "true"
	assert "display: none" in (root.get("style") or "")


@pytest.mark.parametrize("name", sorted(SYMBOLS))
def test_each_symbol_is_the_drawing_of_the_design_as_one_shape_cut_by_the_even_odd_rule(name):
	(shape,) = [element for element in symbols()[name].iter() if element.tag in SHAPES]
	assert shape.tag == f"{SVG}path"
	assert shape.get("fill-rule") == "evenodd"
	assert shape.get("fill") == "currentColor"
	assert commands(shape.get("d")) == commands(SYMBOLS[name][1])


def test_no_icon_uses_fixed_colours_anywhere_in_the_sprite():
	# The desk sets the colour of the icon in both themes; a colour in the sprite would win over it.
	assert not COLOUR.search(SPRITE.read_text(encoding="utf-8"))


# The logo


def test_the_logo_is_an_image_named_stempelwerk():
	root = parse(LOGO)
	assert root.get("role") == "img"
	title = root.find(f"{SVG}title")
	assert title is not None
	assert title.text == "Stempelwerk"
	assert root.get("fill") == "currentColor"


def test_the_mark_of_the_logo_is_the_drawing_of_the_design():
	root = parse(LOGO)
	(mark,) = [element for element in root if element.tag == f"{SVG}path"]
	assert mark.get("fill-rule") == "evenodd"
	assert commands(mark.get("d")) == commands(MARK_24)


def test_the_logo_is_drawn_in_the_two_colours_of_the_design_and_no_other():
	styles = "".join(style.text or "" for style in parse(LOGO).iter(f"{SVG}style"))
	colours = {colour.upper() for colour in re.findall(r"#[0-9a-fA-F]{3,8}\b", styles)}
	assert colours == {LIGHT, DARK}
	assert not re.search(r"\b(?:rgba?|hsla?)\(", styles)
	# The lighter violet is the one of the dark colour scheme.
	dark = styles[styles.index("prefers-color-scheme: dark") :]
	assert DARK.lower() in dark.lower()
	assert LIGHT.lower() not in dark.lower()


def test_the_wordmark_is_paths_not_live_text():
	root = parse(LOGO)
	assert [element.tag for element in root.iter() if element.tag in LIVE_TEXT] == []
	(group,) = root.findall(f"{SVG}g")
	letters = group.findall(f"{SVG}path")
	assert len(letters) == len("Stempelwerk")


# hooks.py


def test_hooks_give_the_desk_the_sprite_at_the_path_frappe_serves_it_from():
	assert hooks.app_include_icons == [f"{ASSETS}icons/module-icons.svg"]
	(url,) = hooks.app_include_icons
	assert (APP / "public" / url.removeprefix(ASSETS)) == SPRITE


# The documents of the menu


def test_the_documents_lie_where_frappe_imports_them_from_and_are_named_like_their_files():
	assert (APP / "modules.txt").read_text(encoding="utf-8").split() == [MODULE]
	for path in (WORKSPACE, SIDEBAR, DOCK):
		document = read_json(path)
		# Frappe imports a standard record from <folder>/<doctype>/<name>/<name>.json, the name scrubbed.
		scrubbed = document["name"].lower().replace(" ", "_")
		assert path.parent.name == path.stem == scrubbed
		assert path.parent.parent.name == document["doctype"].lower().replace(" ", "_")
	assert WORKSPACE.parents[2] == SIDEBAR.parents[2] == MODULE_FOLDER
	assert DOCK.parents[2] == APP


def test_the_workspace_is_a_public_standard_workspace_of_the_module_with_the_icon_of_the_app():
	workspace = read_json(WORKSPACE)
	assert set(workspace) <= DOCUMENT_KEYS | WORKSPACE_FIELDS
	assert {key for key, value in workspace.items() if value} >= WORKSPACE_REQUIRED
	assert {
		key: workspace[key]
		for key in ("doctype", "name", "label", "title", "module", "type", "public", "standard", "icon")
	} == {
		"doctype": "Workspace",
		"name": "Stempelwerk",
		"label": "Stempelwerk",
		"title": "Stempelwerk",
		"module": MODULE,
		"type": "Workspace",
		"public": 1,
		"standard": 1,
		"icon": NAME,
	}
	assert workspace["for_user"] == ""


def test_the_workspace_shows_every_shortcut_it_defines_and_no_other():
	workspace = read_json(WORKSPACE)
	blocks = json.loads(workspace["content"])
	assert isinstance(blocks, list)
	shown = sorted(block["data"]["shortcut_name"] for block in blocks if block["type"] == "shortcut")
	assert shown == sorted(shortcut["label"] for shortcut in workspace["shortcuts"])


def test_the_workspace_is_for_the_roles_of_the_import_overview():
	# install.py: the app creates no role of its own. Whoever may open the page finds the way to it.
	roles = read_json(WORKSPACE)["roles"]
	assert all(set(row) == {"role"} for row in roles)
	assert sorted(row["role"] for row in roles) == sorted(api_contract.PAGE_ROLES)


def test_the_sidebar_is_a_standard_sidebar_of_the_module_and_shows_the_icon_in_its_header():
	sidebar = read_json(SIDEBAR)
	assert set(sidebar) <= DOCUMENT_KEYS | SIDEBAR_FIELDS
	assert {
		key: sidebar[key] for key in ("doctype", "name", "title", "module", "app", "standard", "header_icon")
	} == {
		"doctype": "Sidebar",
		"name": "Stempelwerk",
		"title": "Stempelwerk",
		"module": MODULE,
		"app": NAME,
		"standard": 1,
		"header_icon": NAME,
	}


def test_the_sidebar_opens_on_the_dashboard_and_holds_links_only():
	items = read_json(SIDEBAR)["items"]
	assert items
	for item in items:
		assert set(item) <= SIDEBAR_ITEM_FIELDS, item
		assert item["type"] == "Link"
		assert item["link_type"] in SIDEBAR_LINK_TYPES
		assert item["link_to"]
		assert item["icon"]
	# The rail, and with it the app, opens on the first item its user may see.
	assert (items[0]["link_type"], items[0]["link_to"]) == ("Page", "stempelwerk-dashboard")


def test_the_rail_of_erpnext_gets_one_entry_for_the_sidebar_with_the_icon_of_the_app():
	dock = read_json(DOCK)
	assert set(dock) <= DOCUMENT_KEYS | DOCK_FIELDS
	# A standard dock is named after its app (Dock.autoname); mounted on ERPNext, its entry joins ERPNext's rail.
	assert {key: dock[key] for key in ("doctype", "name", "app", "standard", "user", "mount_on")} == {
		"doctype": "Dock",
		"name": NAME,
		"app": NAME,
		"standard": 1,
		"user": "",
		"mount_on": "erpnext",
	}
	(entry,) = dock["items"]
	assert set(entry) <= DOCK_ITEM_FIELDS
	# An entry of an app's own dock needs an icon and a title of its own (Dock.validate_added_rows).
	assert {key: entry[key] for key in ("link_type", "link_to", "icon", "title")} == {
		"link_type": "Sidebar",
		"link_to": read_json(SIDEBAR)["name"],
		"icon": NAME,
		"title": "Stempelwerk",
	}


def test_every_icon_the_menu_and_the_page_name_for_the_app_is_a_symbol_of_its_sprite():
	named = [
		read_json(WORKSPACE)["icon"],
		read_json(SIDEBAR)["header_icon"],
		read_json(DOCK)["items"][0]["icon"],
		read_json(PAGE)["icon"],
	]
	assert named == [NAME, NAME, NAME, NAME]
	assert {symbol_of(icon) for icon in named} <= included_symbols()


# The page "Import overview"

PAGE_NAME = "stempelwerk-import"
PAGE_TITLE = "Import overview"
# Frappe imports a standard Page from <module folder>/page/<scrubbed name>/<scrubbed name>.json and the desk loads
# the script of the same name beside it (load_assets in frappe/core/doctype/page/page.py at v16.61.0).
PAGE = MODULE_FOLDER / "page" / "stempelwerk_import" / "stempelwerk_import.json"
PAGE_SCRIPT = PAGE.with_suffix(".js")
BUNDLE = "import.bundle.js"
# The fields of the DocType Page at v16.61.0 (frappe/core/doctype/page/page.json), the layout fields left out.
PAGE_FIELDS = {
	"system_page",
	"page_name",
	"title",
	"icon",
	"module",
	"type",
	"island",
	"restrict_to_domain",
	"standard",
	"roles",
	"script",
	"style",
	"content",
}


def test_the_page_lies_where_frappe_imports_it_from():
	page = read_json(PAGE)
	scrubbed = page["name"].lower().replace("-", "_").replace(" ", "_")
	assert PAGE.parent.name == PAGE.stem == scrubbed
	assert PAGE.parent.parent.name == "page"
	assert PAGE.parents[2] == MODULE_FOLDER
	assert (PAGE.parent / "__init__.py").is_file()
	assert (PAGE.parent.parent / "__init__.py").is_file()
	assert PAGE_SCRIPT.is_file()
	# The folder holds the document, its script, its style and the marker of the package, and nothing else.
	assert sorted(path.name for path in PAGE.parent.iterdir() if path.name != "__pycache__") == [
		"__init__.py",
		"stempelwerk_import.css",
		"stempelwerk_import.js",
		"stempelwerk_import.json",
	]


def test_the_page_is_a_standard_page_of_the_module_for_the_roles_of_the_contract():
	page = read_json(PAGE)
	assert set(page) <= DOCUMENT_KEYS | PAGE_FIELDS
	assert {
		key: page[key]
		for key in ("doctype", "name", "page_name", "title", "module", "standard", "system_page")
	} == {
		"doctype": "Page",
		"name": PAGE_NAME,
		"page_name": PAGE_NAME,
		"title": PAGE_TITLE,
		"module": MODULE,
		"standard": "Yes",
		"system_page": 0,
	}
	# The desk opens the page for exactly the roles the methods behind it answer to.
	assert all(set(row) == {"role"} for row in page["roles"])
	assert [row["role"] for row in page["roles"]] == list(api_contract.PAGE_ROLES)
	# The script comes from the file beside the document; nothing is run or styled from the document itself.
	assert (page["script"], page["style"], page["content"]) == (None, None, None)


def test_the_page_script_hands_the_wrapper_to_the_bundle_and_fails_politely_without_it():
	script = PAGE_SCRIPT.read_text(encoding="utf-8")
	assert f'frappe.pages["{PAGE_NAME}"].on_page_load = function (wrapper) {{' in script
	assert f'frappe.pages["{PAGE_NAME}"].on_page_show = function (wrapper) {{' in script
	assert "frappe.ui.make_app_page({" in script
	assert f'__("{PAGE_TITLE}")' in script
	assert f'.require("{BUNDLE}")' in script
	# The bundle is the entry Frappe's build makes of the file of that name under public/js.
	assert (APP / "public" / "js" / "import" / BUNDLE).is_file()
	assert "window.stempelwerk.import.Page" in script
	assert re.search(r"new Page\(\{ wrapper: \w+, page: wrapper\.page \}\)", script)
	# Shown again, the page reads its address anew.
	assert re.search(r"on_page_show = function \(wrapper\) \{.*\.show\(\);", script, re.DOTALL)
	# Without the bundle in the manifest, or when it fails to load or lacks the page, a notice is shown.
	assert f'manifest["{BUNDLE}"]' in script
	assert ".catch(unavailable)" in script
	assert script.count("unavailable()") >= 2
	# The desk runs page scripts in its global scope: a name declared there would clash on the next load.
	assert re.findall(r"^(?:const|let|var|function|class)\b", script, re.MULTILINE) == []


def test_the_page_script_leaves_the_address_of_the_page_to_the_bundle():
	# The filters live in the query string, which the bundle writes itself; a route set from here would render the
	# page anew.
	script = PAGE_SCRIPT.read_text(encoding="utf-8")
	assert "set_route" not in script
	assert "pushState" not in script and "replaceState" not in script
	assert "route_options" not in script


def test_the_menu_of_the_page_is_filled_in_one_place_the_bundle():
	# The bundle knows who may open the settings and holds the shortcuts, so it alone fills the menu of the page
	# head: the page script adds no item, the shell adds the items of one list, and that list names each once.
	script = PAGE_SCRIPT.read_text(encoding="utf-8")
	assert "add_menu_item" not in script
	assert "can_read" not in script
	source = APP / "public" / "js" / "import"
	adding = {
		path.relative_to(source).as_posix(): path.read_text(encoding="utf-8").count("add_menu_item(")
		for path in sorted(source.rglob("*"))
		if path.suffix in {".js", ".vue"} and "add_menu_item(" in path.read_text(encoding="utf-8")
	}
	assert adding == {"Import.vue": 1}
	menu = (source / "menu.js").read_text(encoding="utf-8")
	assert re.findall(r'label: __\("([^"]+)"\)', menu) == [
		"Keyboard shortcuts",
		"Mappings",
		"Fetch log",
		"Settings",
	]
	# Whether the user may read the fetch log and the mappings is asked of the desk, by the names of the DocTypes.
	bundle = (source / BUNDLE).read_text(encoding="utf-8")
	assert "frappe.model.can_read(" in bundle
	store = (source / "store.js").read_text(encoding="utf-8")
	assert 'FETCH_LOG_DOCTYPE = "Kimai Fetch Log"' in store
	assert 'MAPPING_DOCTYPE = "Kimai Mapping"' in store


def test_the_bundle_lets_go_of_the_store_when_the_page_goes():
	# While a fetch is under way the store reads its state again on an interval; a page that is destroyed stops it.
	bundle = (APP / "public" / "js" / "import" / BUNDLE).read_text(encoding="utf-8")
	destroy = bundle[bundle.index("\tdestroy() {") :]
	assert "this.store.stop();" in destroy[: destroy.index("\n\t}")]


# What the menu leads to, in its order: the sidebar, and the workspace for a bookmark from before the dashboard.
MENU = [
	("Page", "stempelwerk-dashboard", "Dashboard"),
	("Page", PAGE_NAME, PAGE_TITLE),
	("DocType", "Kimai Connection", "Settings"),
]


def test_the_sidebar_and_the_workspace_lead_to_the_dashboard_the_import_overview_and_the_settings():
	items = read_json(SIDEBAR)["items"]
	assert [(item["link_type"], item["link_to"], item["label"]) for item in items] == MENU
	# Symbols of the desk's own set (frappe/public/icons/lucide/icons.svg at v16.61.0).
	assert [item["icon"] for item in items] == ["layout-grid", "list-checks", "settings"]
	# Frappe leaves an item out for a user without the right to its target; none is hidden by the file itself.
	assert [item["hidden"] for item in items] == [0, 0, 0]
	workspace = read_json(WORKSPACE)
	assert [(row["type"], row["link_to"], row["label"]) for row in workspace["shortcuts"]] == MENU
	blocks = json.loads(workspace["content"])
	assert [(block["type"], block["data"]["shortcut_name"]) for block in blocks] == [
		("shortcut", label) for _kind, _target, label in MENU
	]
	assert len({block["id"] for block in blocks}) == len(MENU)
	# The rail leads to the sidebar, which leads to the pages.
	(entry,) = read_json(DOCK)["items"]
	assert (entry["link_type"], entry["link_to"]) == ("Sidebar", read_json(SIDEBAR)["name"])


def test_everything_the_menu_leads_to_is_a_document_of_the_app():
	for kind, target, _label in MENU:
		scrubbed = target.lower().replace("-", "_").replace(" ", "_")
		document = read_json(MODULE_FOLDER / kind.lower() / scrubbed / f"{scrubbed}.json")
		assert (document["doctype"], document["name"], document["module"]) == (kind, target, MODULE)


def test_the_removal_knows_the_page_by_its_name():
	# install.py imports frappe, so its constant is read from the source.
	source = (APP / "install.py").read_text(encoding="utf-8")
	assert f'\nPAGE = "{PAGE_NAME}"\n' in source
	assert f'\nDASHBOARD_PAGE = "{DASHBOARD_NAME}"\n' in source


# The brand mark in the head of the page
#
# The title of a desk page is the last crumb of the trail in its title area, and Page.set_title takes the name of an
# icon to draw before it (frappe/public/js/frappe/ui/page.js:1086-1108 at v16.61.0). The page names the mark of the
# sprite there, and the style beside the page script gives it the violet of the logo in each theme.

PAGE_STYLE = PAGE.with_suffix(".css")
MARK = "stempelwerk-lg"
PAGE_ELEMENT = f"#page-{PAGE_NAME}"


def rules(css: str) -> list[tuple[str, str, str]]:
	"""The rules of a flat stylesheet as (the at-rule around it or "", its selector, its declarations)."""
	css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
	found = []
	for media, inner, selector, body in re.findall(
		r"(@media[^{]+)\{((?:[^{}]*\{[^{}]*\})+)\s*\}|([^{}@]+)\{([^{}]*)\}", css
	):
		if media:
			found += [
				(" ".join(media.split()), " ".join(selector.split()), body)
				for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", inner)
			]
		else:
			found.append(("", " ".join(selector.split()), body))
	return found


def test_the_rules_of_a_stylesheet_are_read_with_the_condition_around_them():
	css = "/* a { b: c } */ a , b { c: d } @media (max-width: 1px) { e { f: g } h { i: j } } k { l: m }"
	assert rules(css) == [
		("", "a , b", " c: d "),
		("@media (max-width: 1px)", "e", " f: g "),
		("@media (max-width: 1px)", "h", " i: j "),
		("", "k", " l: m "),
	]


def test_the_page_draws_the_mark_of_the_sprite_before_its_title():
	script = PAGE_SCRIPT.read_text(encoding="utf-8")
	assert symbol_of(MARK) in included_symbols()
	assert symbol_of(MARK) == "icon-stempelwerk-lg"
	# The icon goes in with the title the page has, each time the page is shown: the desk writes the trail anew
	# after on_page_load (frappe/public/js/frappe/views/pageview.js:118-119 at v16.61.0), which would drop it.
	shown = script[script.index(f'frappe.pages["{PAGE_NAME}"].on_page_show') :]
	assert f'wrapper.page.set_title(wrapper.page.title, "{MARK}")' in shown
	# Nothing is drawn into the head by hand, where the next painting of the trail would wipe it.
	assert "title-area" not in script and "get_title_area" not in script
	assert "<svg" not in script


def test_the_style_of_the_page_gives_the_mark_the_colour_of_the_logo_in_each_theme():
	css = PAGE_STYLE.read_text(encoding="utf-8")
	found = rules(css)
	colours = {
		(selector, colour.upper())
		for media, selector, body in found
		for colour in re.findall(r"--stempelwerk-brand:\s*(#[0-9a-fA-F]{6})\s*;", body)
		if not media
	}
	# The desk resolves the theme to light or dark on the root element (frappe.ui.set_theme in
	# frappe/public/js/frappe/ui/theme_switcher.js:174-183 at v16.61.0).
	assert colours == {(PAGE_ELEMENT, LIGHT), (f'[data-theme="dark"] {PAGE_ELEMENT}', DARK)}
	# No other colour of its own, in any spelling.
	assert {colour.upper() for colour in re.findall(r"#[0-9a-fA-F]{3,8}\b", css)} == {LIGHT, DARK}
	assert not re.search(r"\b(?:rgba?|hsla?)\(", css)
	painted = [body for _media, _selector, body in found if re.search(r"(?<![-\w])color:", body)]
	assert painted and all("color: var(--stempelwerk-brand)" in body for body in painted)


def test_the_style_of_the_page_reaches_nothing_but_the_mark_of_this_page():
	css = PAGE_STYLE.read_text(encoding="utf-8")
	found = rules(css)
	assert found
	mark = f'{PAGE_ELEMENT} .title-area .es-breadcrumbs__item[aria-current="page"] > svg'
	assert {selector for _media, selector, _body in found} == {
		PAGE_ELEMENT,
		f'[data-theme="dark"] {PAGE_ELEMENT}',
		mark,
	}
	# 24 pixels, 20 below the first breakpoint of the page.
	sizes = {
		media: re.findall(r"(?<![-\w])(?:width|height):\s*(\d+px)", body)
		for media, selector, body in found
		if selector == mark
	}
	assert sizes == {"": ["24px", "24px"], "@media (max-width: 767px)": ["20px", "20px"]}
	# Nothing is fetched and nothing overrides the desk by force.
	assert "url(" not in css and "@import" not in css and "!important" not in css


# The page "Dashboard"
#
# Built like the import overview: a standard Page of the module whose script makes the frame and hands it to a bundle
# of its own.

DASHBOARD_NAME = "stempelwerk-dashboard"
DASHBOARD_TITLE = "Dashboard"
DASHBOARD = MODULE_FOLDER / "page" / "stempelwerk_dashboard" / "stempelwerk_dashboard.json"
DASHBOARD_SCRIPT = DASHBOARD.with_suffix(".js")
DASHBOARD_BUNDLE = "dashboard.bundle.js"
DASHBOARD_SOURCE = APP / "public" / "js" / "dashboard"


def test_the_dashboard_lies_where_frappe_imports_it_from():
	page = read_json(DASHBOARD)
	assert DASHBOARD.parent.name == DASHBOARD.stem == page["name"].replace("-", "_")
	assert sorted(path.name for path in DASHBOARD.parent.iterdir() if path.name != "__pycache__") == [
		"__init__.py",
		"stempelwerk_dashboard.css",
		"stempelwerk_dashboard.js",
		"stempelwerk_dashboard.json",
	]


def test_the_dashboard_is_a_standard_page_like_the_import_overview():
	page, overview = read_json(DASHBOARD), read_json(PAGE)
	own = {"name": DASHBOARD_NAME, "page_name": DASHBOARD_NAME, "title": DASHBOARD_TITLE}
	assert {key: page[key] for key in own} == own
	moments = {"creation", "modified"}
	assert {key: value for key, value in page.items() if key not in {*own, *moments}} == {
		key: value for key, value in overview.items() if key not in {*own, *moments}
	}
	assert [row["role"] for row in page["roles"]] == list(api_contract.PAGE_ROLES)


def test_the_script_of_the_dashboard_hands_the_wrapper_to_its_bundle_and_fails_politely_without_it():
	script = DASHBOARD_SCRIPT.read_text(encoding="utf-8")
	assert f'frappe.pages["{DASHBOARD_NAME}"].on_page_load = function (wrapper) {{' in script
	assert "frappe.ui.make_app_page({" in script
	assert f'__("{DASHBOARD_TITLE}")' in script
	assert f'.require("{DASHBOARD_BUNDLE}")' in script
	assert (DASHBOARD_SOURCE / DASHBOARD_BUNDLE).is_file()
	assert "window.stempelwerk.dashboard.Page" in script
	assert re.search(r"new Page\(\{ wrapper: \w+, page: wrapper\.page \}\)", script)
	assert f'manifest["{DASHBOARD_BUNDLE}"]' in script
	assert ".catch(unavailable)" in script
	assert script.count("unavailable()") >= 2
	assert re.findall(r"^(?:const|let|var|function|class)\b", script, re.MULTILINE) == []
	# The mark and the new reading each time the page is shown, as on the import overview.
	shown = script[script.index(f'frappe.pages["{DASHBOARD_NAME}"].on_page_show') :]
	assert f'wrapper.page.set_title(wrapper.page.title, "{MARK}")' in shown
	assert ".show();" in shown
	assert "set_route" not in script and "add_menu_item" not in script


def test_the_style_of_the_dashboard_is_the_one_of_the_import_overview_for_its_own_element():
	css = DASHBOARD.with_suffix(".css").read_text(encoding="utf-8")
	element = f"#page-{DASHBOARD_NAME}"
	assert rules(css) == [
		(media, selector.replace(PAGE_ELEMENT, element), body)
		for media, selector, body in rules(PAGE_STYLE.read_text(encoding="utf-8"))
	]


def test_the_menu_of_the_dashboard_is_filled_in_one_place_by_the_rights_the_desk_knows():
	adding = {
		path.relative_to(DASHBOARD_SOURCE).as_posix(): path.read_text(encoding="utf-8").count(
			"add_menu_item("
		)
		for path in sorted(DASHBOARD_SOURCE.rglob("*"))
		if path.suffix in {".js", ".vue"} and "add_menu_item(" in path.read_text(encoding="utf-8")
	}
	assert adding == {"Dashboard.vue": 1}
	menu = (DASHBOARD_SOURCE / "menu.js").read_text(encoding="utf-8")
	assert re.findall(r'label: __\("([^"]+)"\)', menu) == ["Mappings", "Fetch log", "Settings", "Reload"]
	bundle = (DASHBOARD_SOURCE / DASHBOARD_BUNDLE).read_text(encoding="utf-8")
	assert "frappe.model.can_read(" in bundle and "frappe.model.can_create(" in bundle
	store = (DASHBOARD_SOURCE / "store.js").read_text(encoding="utf-8")
	for name in ("Kimai Fetch Log", "Kimai Mapping", "Timesheet"):
		assert f'"{name}"' in store


def test_the_bundle_of_the_dashboard_lets_go_of_the_store_when_the_page_goes():
	bundle = (DASHBOARD_SOURCE / DASHBOARD_BUNDLE).read_text(encoding="utf-8")
	destroy = bundle[bundle.index("\tdestroy() {") :]
	assert "this.store.stop();" in destroy[: destroy.index("\n\t}")]


def test_the_dashboard_asks_the_methods_of_the_page_and_shows_no_amount():
	# The three reads of the contract and "Fetch now", through the API module of the import overview; a number on it is
	# a count or a sum of hours.
	sources = {
		path.name: path.read_text(encoding="utf-8")
		for path in sorted(DASHBOARD_SOURCE.rglob("*"))
		if path.suffix in {".js", ".vue"}
	}
	assert sources
	called = {name for text in sources.values() for name in re.findall(r"\bapis?\.(?:\w+\.)?(\w+)\(", text)}
	assert called <= {"fetch_now", "fetch_status", "setup_status", "overview", "subscribe"}
	assert [name for name, text in sources.items() if "frappe.call" in text] == []
	assert [name for name, text in sources.items() if re.search(r"currency|\bamount\b|_rate\b", text)] == []


# Nothing of the invoicing flow
#
# The app imports time entries as Timesheets and marks them in Kimai; ERPNext bills them with its own means. What
# once turned them into invoices is gone, and this guard keeps it from coming back: no file, no DocType, no page, no
# print format, no hook, no field and no setting for an invoice draft, its preview, the rounding and grouping of its
# lines, the exclusion of entries, a batch run or an activity report.

ROOT = APP.parent
# The words of the removed flow, as a text of the app would have to spell them.
REMOVED = re.compile(
	r"invoic|billing|batch|preview|\brounding|grouping|exclu(?:sion|ded)|\bexclude\b|activity[ _]report|default_item|wkhtmltopdf",
	re.IGNORECASE,
)
# A path says less than a text, so a file is also refused for a word a text may use: a Timesheet is a draft, too.
REMOVED_PATH = re.compile(rf"{REMOVED.pattern}|draft|report", re.IGNORECASE)
# The two fields of ERPNext's Timesheet Detail the fetch fills (erpnext/projects/doctype/timesheet_detail at
# v16.61.0). They are ERPNext's names and say nothing about the app.
ERPNEXT_NAMES = ("billing_hours", "billing_rate")
# The tests that name a word of the removed flow to prove its absence, each with what it proves. The last one names
# it for what ERPNext does with an imported Timesheet, which is the other half of the same proof.
GUARDS = {
	"tests/test_app_files.py": "this guard",
	"tests/test_no_invoicing.py": "no statement and no source names the invoice",
	"tests/test_fetch_rules.py": "no detail of a fetch names an invoice",
	"tests/test_export_rules.py": "no target and no detail of the export mark names an invoice",
	"tests/test_timesheet_fields.py": "no description of a field names an invoice",
	"tests/test_erpnext_billing.py": "ERPNext pulls an imported Timesheet into an invoice with its own means",
}
TEXT = {
	".py",
	".json",
	".js",
	".vue",
	".html",
	".css",
	".csv",
	".txt",
	".svg",
	".md",
	".toml",
	".mjs",
	".yml",
}
NO_SOURCE = {"__pycache__", "node_modules", "dist", "shots"}
DOCTYPES = {
	"stempelwerk_settings",
	"kimai_connection",
	"kimai_connection_customer",
	"stempelwerk_release",
	"kimai_mapping",
	"kimai_fetch_log",
	"kimai_fetch_log_detail",
	"kimai_sync_item",
	"kimai_sync_log",
	"kimai_sync_log_detail",
}
SETTINGS = MODULE_FOLDER / "doctype" / "stempelwerk_settings" / "stempelwerk_settings.json"
OUTSIDE = (ROOT / "pyproject.toml", ROOT / ".github" / "workflows" / "app.yml")


def app_files() -> list[Path]:
	return sorted(
		path
		for path in APP.rglob("*")
		if path.is_file() and not NO_SOURCE & set(path.parts) and not path.name.startswith(".")
	)


def named(text: str) -> list[str]:
	"""The words of the removed flow a text holds, ERPNext's own field names taken out first."""
	for name in ERPNEXT_NAMES:
		text = text.replace(name, "")
	return REMOVED.findall(text)


def texts_of(value: object) -> list[str]:
	"""Every key and every text of a document, however deep."""
	if isinstance(value, dict):
		return [text for key, item in value.items() for text in (key, *texts_of(item))]
	if isinstance(value, list | tuple):
		return [text for item in value for text in texts_of(item)]
	return [value] if isinstance(value, str) else []


def test_the_guard_finds_each_word_of_the_removed_flow_and_spares_the_names_of_erpnext():
	assert named("The Sales Invoice draft and its preview") == ["Invoic", "preview"]
	assert len(named("billing page, Billing Run, batch, rounding rule, grouping")) == 5
	assert len(named("excluded, an exclusion, exclude and include")) == 3
	assert named("EXCLUDE_SELECT_OPTIONS of Frappe; the query leaves them out; surrounding space") == []
	assert len(named("Activity Report activity_report default_item wkhtmltopdf")) == 4
	assert named('row.billing_hours = hours; "billing_rate": 0') == []
	assert named("a Timesheet draft that is mapped and marked as exported") == []
	assert REMOVED_PATH.search("tests/draft_case.py") and REMOVED_PATH.search("billing/report.py")
	assert not REMOVED_PATH.search("kimai/export_rules.py")
	assert texts_of({"a": [{"b": "c"}, 1], "d": None}) == ["a", "b", "c", "d"]


def test_no_file_and_no_folder_is_named_after_the_removed_flow():
	files = app_files()
	assert len(files) > 50
	# A guard is named after what it keeps away.
	names = [str(path.relative_to(APP)) for path in files]
	assert [name for name in names if name not in GUARDS and REMOVED_PATH.search(name)] == []


def test_no_text_of_the_app_names_the_removed_flow():
	found = []
	for path in [*app_files(), *OUTSIDE]:
		relative = str(path.relative_to(APP if APP in path.parents else ROOT))
		if path.suffix not in TEXT or relative in GUARDS:
			continue
		for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
			if named(line):
				found.append(f"{relative}:{number}")
	assert found == []
	# Every guard that is spared still exists, so the list cannot hide a file that came back under its name.
	assert all((APP / name).is_file() for name in GUARDS)


def test_the_module_holds_the_doctypes_of_the_import_and_no_print_format():
	assert {path.name for path in (MODULE_FOLDER / "doctype").iterdir() if path.is_dir()} - {
		"__pycache__"
	} == DOCTYPES
	assert not (MODULE_FOLDER / "print_format").exists()
	assert not (APP / "billing").exists()


def test_no_hook_belongs_to_the_removed_flow():
	values = {name: value for name, value in vars(hooks).items() if not name.startswith("__")}
	assert [name for name, value in values.items() if named(name) or named(repr(value))] == []
	# Nothing renders a print format of the app, and no DocType of the app lets a linked document go.
	assert "jinja" not in values
	assert "ignore_links_on_delete" not in values
	assert set(values.get("doc_events", {})) <= {
		"Company",
		"Timesheet",
		"Customer",
		"Project",
		"Activity Type",
		"Employee",
		"Sales Order",
	}
	scheduled = [method for methods in hooks.scheduler_events["cron"].values() for method in methods]
	assert scheduled == ["stempelwerk.kimai.fetch.scheduled", "stempelwerk.sync.run.scheduled"]


def test_the_fields_on_the_timesheet_know_mapped_and_unmapped_and_nothing_of_an_invoice():
	from stempelwerk import timesheet_fields

	assert [state.value for state in timesheet_fields.State] == ["Unmapped", "Mapped"]
	state = next(field for field in timesheet_fields.FIELDS if field["fieldname"] == timesheet_fields.STATE)
	assert (state["label"], state["options"]) == ("Mapping State", "\nUnmapped\nMapped")
	assert [field["fieldname"] for field in timesheet_fields.FIELDS if named(field["fieldname"])] == []
	assert [text for field in timesheet_fields.FIELDS for text in texts_of(dict(field)) if named(text)] == []


def test_the_settings_hold_the_company_under_timesheets_and_no_item():
	settings = read_json(SETTINGS)
	assert [text for text in texts_of(settings) if named(text)] == []
	fields = settings["fields"]
	assert [field["fieldname"] for field in fields] == settings["field_order"]
	assert "Item" not in {field.get("options") for field in fields}
	# The section a field stands in is the last Section Break before it.
	section = None
	for field in fields:
		if field["fieldtype"] == "Section Break":
			section = field
		if field["fieldname"] == "company":
			break
	assert (section["fieldname"], section["label"]) == ("section_timesheets", "Timesheets")


def test_the_menu_leads_to_nothing_of_the_removed_flow():
	for path in (WORKSPACE, SIDEBAR, DOCK):
		assert [text for text in texts_of(read_json(path)) if named(text)] == [], path.name
	pages = MODULE_FOLDER / "page"
	assert [path.name for path in pages.iterdir() if path.is_dir() and REMOVED_PATH.search(path.name)] == []


# The documentation site


DOCS = APP.parent / "docs"
DOCS_LOGO = DOCS / "stempelwerk-logo.svg"


def test_the_documentation_site_serves_the_logo_of_the_app_unchanged():
	# Pages serves the folder docs/ alone, so the site needs a copy of its own; a copy that drifts would show
	# another logo there than in the desk and in the readme.
	assert DOCS_LOGO.read_bytes() == LOGO.read_bytes()


def test_the_start_page_of_the_documentation_is_headed_by_the_logo_like_the_readme():
	heading = '# <img src="stempelwerk-logo.svg" alt="Stempelwerk" height="32">'
	assert (DOCS / "index.md").read_text(encoding="utf-8").splitlines()[0] == heading
	readme = (APP.parent / "README.md").read_text(encoding="utf-8").splitlines()[0]
	assert readme == heading.replace('src="', 'src="stempelwerk/public/images/')


def test_every_other_page_of_the_documentation_is_headed_by_the_logo_as_the_link_to_the_start_page():
	layout = (DOCS / "_layouts" / "default.html").read_text(encoding="utf-8")
	assert '{% unless page.url == "/" %}' in layout
	assert (
		'<img src="{{ "/stempelwerk-logo.svg" | relative_url }}" alt="{{ site.title }}" height="32">'
		in layout
	)
	assert "{{ site.title }}</a>" not in layout
