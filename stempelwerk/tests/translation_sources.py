"""Every text of Stempelwerk that Frappe translates, collected from the source without a bench and without importing
frappe, and the rows of a translation file read the way Frappe reads them.

What counts follows Frappe 16 as of the tag v16.62.0, so that the guard demands a German row for exactly the texts
the desk and the server look up:

- Python: calls of `_`, `_lt` and `N_`, bare or as `frappe._` and so on, the keywords of Frappe's own extraction
  (`frappe/gettext/translate.py`, PYTHON_KEYWORDS). `N_` translates nothing; it marks a text that the code passes
  through `_` or `__` later, for instance a label kept in a constant or a word the server sends to the page.
- Python field definitions: the label, description and select options of every dictionary with the keys
  `fieldname` and `fieldtype`, such as the custom fields the app adds to Timesheet. Frappe extracts none of them,
  yet the form shows them through `__`, as it does the fields of a DocType.
- JavaScript, TypeScript and the script blocks of Vue files: calls of `__`, the function of the desk.
- Vue templates, HTML and Jinja templates, and the template of a Print Format: calls of `__` and of `_`.
- The JSON documents of the app, each by its `doctype`, with the values the extractors under
  `frappe/gettext/extractors/` take from it; a kind of document without a rule here stops the guard, so that a new
  kind is decided on instead of passed over.
- `hooks.py`: `app_title`, which the about dialog and the app switcher pass through `__`, the titles of
  `add_to_apps_screen` and the labels of the standard navbar and help items. Not `app_description`: no part of the
  desk translates it, it is shown nowhere but in the package metadata.
- `modules.txt`: every module name, which the desk shows through `__` in the header of the sidebar and in the
  module switcher.

A text only counts if Frappe would translate it at all (`is_translatable` of `frappe/gettext/extractors/utils.py`):
it has a letter and is no icon class, pixel size or `eval:` expression.

The texts of the tests themselves never reach a user, so the folder `tests` is not read, nor anything built,
installed or hidden.
"""

import ast
import csv
import json
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

APP = Path(__file__).resolve().parents[1]

# A text as Frappe keys it: the English source and, when the call names one, the context that tells two meanings
# of the same word apart. Frappe stores such a row with the context as the third column and looks it up as
# "source:context".
Key = tuple[str, str | None]
Found = Iterator[tuple[Key, str]]

# The Python translation calls and the position of the context among their arguments: frappe._(msg, lang, context),
# frappe._lt(msg, lang, context), frappe.N_(msg, context).
PYTHON_CALLS = {"_": 2, "_lt": 2, "N_": 1}
SCRIPT_CALLS = ("__",)
TEMPLATE_CALLS = ("_", "__")

# Select fields whose options are values, not words; Frappe's extractor leaves them out the same way.
EXCLUDE_SELECT_OPTIONS = frozenset(
	{
		"naming_series",
		"number_format",
		"float_precision",
		"currency_precision",
		"minimum_password_score",
		"icon",
	}
)

SKIPPED_FOLDERS = frozenset({"tests", "node_modules", "__pycache__"})


class SourceError(ValueError):
	"""A text that is meant to be translated but cannot be as written, or a source the collector cannot read with
	certainty. It stops the guard rather than letting a text slip past it."""


def is_translatable(text: str) -> bool:
	return (
		any(char.isascii() and char.isalpha() for char in text)
		and not text.startswith("fa fa-")
		and not text.endswith("px")
		and not text.startswith("eval:")
	)


def collect(app: Path = APP) -> dict[Key, set[str]]:
	"""Every translatable text of the app with the places it comes from, as `path:line` relative to the folder
	that holds the app."""
	found: dict[Key, set[str]] = {}
	for path in files(app):
		where = path.relative_to(app.parent).as_posix()
		code = path.read_text(encoding="utf-8")
		for key, place in texts_of_file(path.relative_to(app), code, where):
			if is_translatable(key[0]):
				found.setdefault(key, set()).add(place)
	return found


def files(app: Path) -> list[Path]:
	"""The source files of the app, in a fixed order so that a failure reads the same on every run."""
	chosen = []
	for path in sorted(app.rglob("*")):
		folders = path.relative_to(app).parts[:-1]
		if not path.is_file() or any(part.startswith(".") or part in SKIPPED_FOLDERS for part in folders):
			continue
		if folders[:2] == ("public", "dist"):
			continue
		chosen.append(path)
	return chosen


def texts_of_file(relative: Path, code: str, where: str) -> Found:
	"""The texts of one file, chosen by what the file is."""
	if relative == Path("modules.txt"):
		yield from module_texts(code, where)
	elif relative == Path("hooks.py"):
		yield from hooks_texts(code, where)
		yield from python_texts(code, where)
		yield from field_texts(code, where)
	elif relative.suffix == ".py":
		yield from python_texts(code, where)
		yield from field_texts(code, where)
	elif relative.suffix in {".js", ".ts"}:
		yield from script_texts(code, where)
	elif relative.suffix == ".vue":
		yield from vue_texts(code, where)
	elif relative.suffix == ".html":
		yield from template_texts(code, where, TEMPLATE_CALLS)
	elif relative.suffix == ".json":
		yield from json_texts(code, where)


# Python


def python_texts(code: str, where: str) -> Found:
	"""The texts of the translation calls of a Python module, read from its syntax tree."""
	for node in ast.walk(ast.parse(code, filename=where)):
		if isinstance(node, ast.Call) and (name := _python_call(node.func)):
			key = _python_key(node, PYTHON_CALLS[name], f"{where}:{node.lineno}")
			if key:
				yield key, f"{where}:{node.lineno}"


def _python_call(func: ast.expr) -> str | None:
	if isinstance(func, ast.Name) and func.id in PYTHON_CALLS:
		return func.id
	if (
		isinstance(func, ast.Attribute)
		and func.attr in PYTHON_CALLS
		and isinstance(func.value, ast.Name)
		and func.value.id == "frappe"
	):
		return func.attr
	return None


def _python_key(node: ast.Call, context_position: int, place: str) -> Key | None:
	if not node.args:
		return None
	text = node.args[0]
	# A formatted or joined string is looked up after the values are in it, so it never matches a row.
	if isinstance(text, ast.JoinedStr | ast.BinOp | ast.Call):
		raise SourceError(f"{place}: a translated text must be one string; pass the values as placeholders")
	# A variable is translated at run time; its words are marked where they are written down, with N_.
	if not (isinstance(text, ast.Constant) and isinstance(text.value, str)):
		return None
	context = next((keyword.value for keyword in node.keywords if keyword.arg == "context"), None)
	if context is None and len(node.args) > context_position:
		context = node.args[context_position]
	if context is None or (isinstance(context, ast.Constant) and context.value is None):
		return text.value, None
	if isinstance(context, ast.Constant) and isinstance(context.value, str):
		return text.value, context.value
	raise SourceError(f"{place}: the context of a translated text must be one string")


def field_texts(code: str, where: str) -> Found:
	"""The texts of the field definitions of a Python module: every dictionary written with the keys `fieldname`
	and `fieldtype`, as the custom fields the app adds to stock DocTypes are. Frappe has no extractor for them, but
	the form shows their label, description and select options through `__` all the same, so they count like the
	fields of a DocType document (`_doctype` below). The module is read without running it, so these values must
	be written out; a field name kept in a constant is fine, it only decides whether select options are values."""
	for node in ast.walk(ast.parse(code, filename=where)):
		if not isinstance(node, ast.Dict):
			continue
		values = {
			key.value: value
			for key, value in zip(node.keys, node.values, strict=True)
			if isinstance(key, ast.Constant) and isinstance(key.value, str)
		}
		if not {"fieldname", "fieldtype"} <= values.keys():
			continue
		fieldtype = _written_out(values["fieldtype"], "fieldtype", where)
		name = values["fieldname"]
		fieldname = name.value if isinstance(name, ast.Constant) else None
		for key in ("label", "description"):
			if key in values:
				yield (_written_out(values[key], key, where), None), f"{where}:{values[key].lineno}"
		options = values.get("options")
		if options is None or fieldtype not in {"Select", "HTML"}:
			continue
		text = _written_out(options, "options", where)
		place = f"{where}:{options.lineno}"
		if fieldtype == "HTML":
			yield (text, None), place
		elif fieldname not in EXCLUDE_SELECT_OPTIONS:
			yield from (
				((option, None), place) for option in text.split("\n") if option and not option.isdigit()
			)


def _written_out(node: ast.expr, key: str, where: str) -> str:
	if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
		raise SourceError(
			f"{where}:{node.lineno}: the {key} of a field definition must be written out as one string, "
			"since the guard reads it without running the module"
		)
	return node.value


# hooks.py and modules.txt


def hooks_texts(code: str, where: str) -> Found:
	"""The titles and labels of hooks.py that the desk translates."""
	for node in ast.parse(code, filename=where).body:
		if not (
			isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
		):
			continue
		name = node.targets[0].id
		place = f"{where}:{node.lineno}"
		if name == "app_title":
			yield (_literal(node.value, str, place), None), place
		elif name == "add_to_apps_screen":
			yield from _labels(_literal(node.value, list, place), "title", place)
		elif name in {"standard_navbar_items", "standard_help_items"}:
			yield from _labels(_literal(node.value, list, place), "item_label", place)


def _literal(node: ast.expr, kind: type, place: str):
	try:
		value = ast.literal_eval(node)
	except ValueError:
		value = None
	if not isinstance(value, kind):
		raise SourceError(
			f"{place}: the hook is read without running hooks.py, so it must be a literal {kind.__name__}"
		)
	return value


def _labels(items: list, field: str, place: str) -> Found:
	for item in items:
		if isinstance(item, dict) and item.get(field):
			yield (item[field], None), place


def module_texts(code: str, where: str) -> Found:
	for number, line in enumerate(code.splitlines(), start=1):
		if line.strip():
			yield (line.strip(), None), f"{where}:{number}"


# JavaScript, Vue and templates


def script_texts(code: str, where: str) -> Found:
	"""The texts of the `__` calls of a script."""
	script = _Script(code, where, SCRIPT_CALLS)
	script.lex(0, "")
	yield from sorted(script.found)


def template_texts(code: str, where: str, names: Iterable[str]) -> Found:
	"""The texts of the translation calls in a template, where everything outside a call is markup or text."""
	script = _Script(code, where, tuple(names))
	for position, char in enumerate(code):
		if char == "(" and script.called_name(position):
			script.call(position)
	yield from sorted(script.found)


def vue_texts(code: str, where: str) -> Found:
	"""A Vue file is read twice: its script blocks as script, the rest as template. Each reading blanks the other
	part with spaces of the same length, so the line numbers stay those of the file."""
	script = []
	template = []
	position = 0
	while (start := code.find("<script", position)) >= 0:
		body = code.index(">", start) + 1
		end = code.index("</script>", body)
		template.append(code[position:body])
		script.append(_blank(code[position:body]))
		template.append(_blank(code[body:end]))
		script.append(code[body:end])
		position = end
	template.append(code[position:])
	script.append(_blank(code[position:]))
	yield from script_texts("".join(script), where)
	yield from template_texts("".join(template), where, SCRIPT_CALLS)


def _blank(text: str) -> str:
	return "".join(char if char == "\n" else " " for char in text)


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": ""}
# After these the parser expects a value, so a slash opens a regular expression rather than dividing.
_BEFORE_VALUE = frozenset("(,=:[!&|?{};+-*%<>~^")
_WORDS_BEFORE_VALUE = frozenset(
	{
		"return",
		"typeof",
		"case",
		"do",
		"else",
		"in",
		"of",
		"new",
		"delete",
		"void",
		"throw",
		"instanceof",
		"yield",
		"await",
	}
)


class _Script:
	"""Just enough of a JavaScript lexer to tell code from strings, comments, template literals and regular
	expressions, so that a call inside a string is not taken for one and a quote inside a regular expression does
	not throw the reading off. Frappe reads scripts with babel's lexer; this one follows the same rules for what a
	translation call is."""

	def __init__(self, code: str, where: str, names: tuple[str, ...]):
		self.code = code
		self.where = where
		self.names = names
		self.found: set[tuple[Key, str]] = set()

	def line(self, position: int) -> int:
		return self.code.count("\n", 0, position) + 1

	def fail(self, position: int, why: str):
		raise SourceError(f"{self.where}:{self.line(position)}: {why}")

	def lex(self, position: int, stops: str) -> int:
		"""Walk the code from `position` and return the position of the first character of `stops` outside any
		bracket, or the end of the code when `stops` is empty."""
		code = self.code
		depth = 0
		previous = ""
		while position < len(code):
			char = code[position]
			if char.isspace():
				position += 1
			elif code.startswith("//", position) or code.startswith("/*", position):
				position = self.skip_comment(position)
			elif char in "'\"":
				position = self.string(position)[1]
				previous = "value"
			elif char == "`":
				position = self.template(position)
				previous = "value"
			elif char == "/" and (
				previous in _BEFORE_VALUE or previous in _WORDS_BEFORE_VALUE or not previous
			):
				position = self.regex(position)
				previous = "value"
			elif char.isalnum() or char in "_$":
				end = position
				while end < len(code) and (code[end].isalnum() or code[end] in "_$"):
					end += 1
				word = code[position:end]
				opening = self.skip_blank(end)
				if word in self.names and opening < len(code) and code[opening] == "(":
					self.call(opening)
				previous = word if word in _WORDS_BEFORE_VALUE else "value"
				position = end
			else:
				if depth == 0 and char in stops:
					return position
				if char in "([{":
					depth += 1
				elif char in ")]}" and depth:
					depth -= 1
				previous = "value" if char in ")]}" else char
				position += 1
		if stops:
			self.fail(position, "the code ends inside a bracket, string or template")
		return position

	def skip_comment(self, position: int) -> int:
		if self.code.startswith("//", position):
			end = self.code.find("\n", position)
			return len(self.code) if end < 0 else end
		end = self.code.find("*/", position + 2)
		if end < 0:
			self.fail(position, "a comment is never closed")
		return end + 2

	def skip_blank(self, position: int) -> int:
		code = self.code
		while position < len(code):
			if code[position].isspace():
				position += 1
			elif code.startswith("//", position) or code.startswith("/*", position):
				position = self.skip_comment(position)
			else:
				break
		return position

	def string(self, position: int) -> tuple[str, int]:
		"""The value of the string literal at `position` and the position after it. A template literal counts only
		without a placeholder: one with `${...}` is looked up after the values are in it."""
		code = self.code
		quote = code[position]
		parts = []
		index = position + 1
		while index < len(code):
			char = code[index]
			if char == "\\" and index + 1 < len(code):
				value, index = self.escape(index + 1)
				parts.append(value)
			elif char == quote:
				return "".join(parts), index + 1
			elif char == "\n" and quote != "`":
				break
			elif quote == "`" and code.startswith("${", index):
				self.fail(index, "a translated text must not hold ${...}; pass the values as placeholders")
			else:
				parts.append(char)
				index += 1
		self.fail(position, "a string is never closed")

	def escape(self, index: int) -> tuple[str, int]:
		code = self.code
		char = code[index]
		if char == "u" and code.startswith("{", index + 1):
			end = code.index("}", index)
			return chr(int(code[index + 2 : end], 16)), end + 1
		if char in "ux":
			width = 4 if char == "u" else 2
			return chr(int(code[index + 1 : index + 1 + width], 16)), index + 1 + width
		return _ESCAPES.get(char, char), index + 1

	def template(self, position: int) -> int:
		"""Skip a template literal, reading the code of its placeholders, which may hold calls of their own."""
		code = self.code
		index = position + 1
		while index < len(code):
			if code[index] == "\\":
				index += 2
			elif code[index] == "`":
				return index + 1
			elif code.startswith("${", index):
				index = self.lex(index + 2, "}") + 1
			else:
				index += 1
		self.fail(position, "a template literal is never closed")

	def regex(self, position: int) -> int:
		code = self.code
		index = position + 1
		in_class = False
		while index < len(code) and code[index] != "\n":
			char = code[index]
			if char == "\\":
				index += 2
				continue
			if char == "[":
				in_class = True
			elif char == "]":
				in_class = False
			elif char == "/" and not in_class:
				index += 1
				while index < len(code) and code[index].isalpha():
					index += 1
				return index
			index += 1
		self.fail(position, "a regular expression is never closed")

	def called_name(self, opening: int) -> bool:
		"""Whether the bracket at `opening` opens a call of one of the names, the name standing on its own."""
		start = opening
		while start and (self.code[start - 1].isalnum() or self.code[start - 1] in "_$"):
			start -= 1
		return self.code[start:opening] in self.names

	def call(self, opening: int):
		"""Note the text of the call whose bracket opens at `opening`, if its first argument is a string."""
		code = self.code
		first = self.skip_blank(opening + 1)
		if first >= len(code) or code[first] not in "'\"`":
			return
		text, after = self.string(first)
		following = self.skip_blank(after)
		if following >= len(code) or code[following] not in ",)":
			self.fail(first, "a translated text must be one string; pass the values as placeholders")
		context = None
		if code[following] == ",":
			# __(text, replacements, context): the context is the third argument, when it is a string.
			second_end = self.lex(following + 1, ",)")
			if code[second_end] == ",":
				third = self.skip_blank(second_end + 1)
				if third < len(code) and code[third] in "'\"":
					context = self.string(third)[0]
		self.found.add(((text, context), f"{self.where}:{self.line(first)}"))


# JSON documents


def json_texts(code: str, where: str) -> Found:
	"""The texts of a document the app ships. JSON that is not a Frappe document, such as a list of fixtures or a
	package manifest, holds none."""
	data = json.loads(code)
	if not (isinstance(data, dict) and isinstance(data.get("doctype"), str)):
		return
	rule = DOCUMENTS.get(data["doctype"])
	if rule is None:
		raise SourceError(
			f"{where}: no rule for the texts of a {data['doctype']} document; add one to "
			"stempelwerk/tests/translation_sources.py after reading Frappe's extractor for it"
		)
	for text, context in rule(data, where):
		if text:
			yield (text, context), where


Rule = Callable[[dict, str], Iterator[Key]]


def _doctype(data: dict, where: str) -> Iterator[Key]:
	"""Name, description, the labels, descriptions, select options and HTML of its fields and the groups of its
	connections. The roles of its permissions are left out: Frappe and ERPNext own those roles and translate them,
	and a second row here would override their wording."""
	yield data.get("name"), None
	yield data.get("description"), None
	for field in data.get("fields", []):
		yield field.get("label"), None
		yield field.get("description"), None
		options = field.get("options")
		if not options:
			continue
		if field.get("fieldtype") == "Select" and field.get("fieldname") not in EXCLUDE_SELECT_OPTIONS:
			yield from ((option, None) for option in options.split("\n") if option and not option.isdigit())
		elif field.get("fieldtype") == "HTML":
			yield options, None
	for link in data.get("links", []):
		yield link.get("group"), None


def _workspace(data: dict, where: str) -> Iterator[Key]:
	"""Its label and those of its charts, cards, links, shortcuts and lists, the descriptions of its links, the
	count formats of its shortcuts and the headers and paragraphs of its content."""
	yield data.get("label"), None
	for part in ("charts", "number_cards", "links", "shortcuts", "quick_lists"):
		for item in data.get(part, []):
			yield item.get("label"), None
	for link in data.get("links", []):
		yield link.get("description"), None
	for shortcut in data.get("shortcuts", []):
		yield shortcut.get("format"), None
	for block in json.loads(data.get("content") or "[]"):
		if block.get("type") in {"header", "paragraph"}:
			yield block.get("data", {}).get("text"), None


def _sidebar(data: dict, where: str) -> Iterator[Key]:
	"""The title and the labels of its items, for a Sidebar and a Workspace Sidebar alike."""
	yield data.get("title"), None
	for item in data.get("items", []):
		yield item.get("label"), None


def _label(data: dict, where: str) -> Iterator[Key]:
	yield data.get("label"), None


def _report(data: dict, where: str) -> Iterator[Key]:
	yield data.get("report_name"), None


def _page(data: dict, where: str) -> Iterator[Key]:
	yield data.get("title") or data.get("name"), None


def _print_format(data: dict, where: str) -> Iterator[Key]:
	"""The translation calls of its template, which Frappe renders with `_` for the server and `__` for scripts.
	Its name is shown as it is: the print view translates only the names of the standard print styles."""
	for key, _place in template_texts(data.get("html") or "", where, TEMPLATE_CALLS):
		yield key


def _nothing(data: dict, where: str) -> Iterator[Key]:
	"""A document whose words the desk shows as they are: the dock draws the titles of its items without `__`."""
	yield from ()


DOCUMENTS: dict[str, Rule] = {
	"DocType": _doctype,
	"Workspace": _workspace,
	"Workspace Sidebar": _sidebar,
	"Sidebar": _sidebar,
	"Desktop Icon": _label,
	"Report": _report,
	"Page": _page,
	"Print Format": _print_format,
	"Dock": _nothing,
}


# The translation file


def read_rows(path: Path) -> list[list[str]]:
	"""The rows of a translation file as Frappe reads them: the csv module's default dialect in UTF-8, and a
	written `\\n` standing for a line break."""
	with path.open(encoding="utf-8", newline="") as file:
		return [[cell.replace("\\n", "\n") for cell in row] for row in csv.reader(file)]


def row_key(row: list[str]) -> Key:
	return row[0], (row[2] if len(row) == 3 and row[2] else None)
