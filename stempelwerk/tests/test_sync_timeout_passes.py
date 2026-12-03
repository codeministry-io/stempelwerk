"""No handler on the way of a run of the master data sync swallows the timeout of the queue.

rq stops a job that runs longer than its timeout with an exception that is a subclass of `Exception`
(stempelwerk.kimai.site.queue_timeout). A handler that catches `Exception` would take it for a failure of its own
and let the job run on without a limit. So every such handler in the modules a run passes through, the hooks, the
run, the reconciliation, the mapping it writes and the controllers of the DocTypes it saves, lets the timeout pass
first: an earlier handler of the same `try` names `queue_timeout()` and raises. A `contextlib.suppress` of
`Exception` cannot do that and is not used there.

The test reads the source and needs no bench."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
# The modules a run of the master data sync passes through, from the hook of a save to the mapping it writes.
ON_THE_WAY = (
	*sorted((APP / "sync").glob("*.py")),
	*sorted((APP / "mapping").glob("*.py")),
	APP / "stempelwerk" / "doctype" / "kimai_mapping" / "kimai_mapping.py",
	APP / "stempelwerk" / "doctype" / "kimai_sync_item" / "kimai_sync_item.py",
	APP / "stempelwerk" / "doctype" / "kimai_sync_log" / "kimai_sync_log.py",
)
BROAD = ("Exception", "BaseException")


def is_broad(node: ast.expr | None) -> bool:
	"""Whether a handler catches everything: a bare `except`, `Exception`, or a tuple that holds it."""
	if node is None:
		return True
	if isinstance(node, ast.Tuple):
		return any(is_broad(element) for element in node.elts)
	return isinstance(node, ast.Name) and node.id in BROAD


def lets_the_timeout_pass(handler: ast.ExceptHandler) -> bool:
	"""`except site.queue_timeout():` with a `raise` in its body."""
	caught = handler.type
	named = isinstance(caught, ast.Call) and getattr(caught.func, "attr", None) == "queue_timeout"
	return named and any(isinstance(node, ast.Raise) and node.exc is None for node in ast.walk(handler))


def findings(source: str) -> list[tuple[int, str]]:
	"""The lines of the handlers that would swallow the timeout of the queue, each with what it is."""
	found = []
	for node in ast.walk(ast.parse(source)):
		if isinstance(node, ast.Try):
			for position, handler in enumerate(node.handlers):
				if is_broad(handler.type) and not any(
					lets_the_timeout_pass(earlier) for earlier in node.handlers[:position]
				):
					found.append((handler.lineno, "except"))
		if isinstance(node, ast.With):
			for item in node.items:
				call = item.context_expr
				if (
					isinstance(call, ast.Call)
					and getattr(call.func, "attr", getattr(call.func, "id", None)) == "suppress"
					and any(is_broad(argument) for argument in call.args)
				):
					found.append((node.lineno, "suppress"))
	return found


def test_the_walk_finds_a_handler_that_swallows_the_timeout_and_passes_one_that_lets_it_through():
	swallowing = "try:\n\twork()\nexcept Exception:\n\tpass\n"
	bare = "try:\n\twork()\nexcept:\n\tpass\n"
	in_a_tuple = "try:\n\twork()\nexcept (ValueError, Exception):\n\tpass\n"
	too_late = "try:\n\twork()\nexcept Exception:\n\tpass\nexcept site.queue_timeout():\n\traise\n"
	not_raised = "try:\n\twork()\nexcept site.queue_timeout():\n\tpass\nexcept Exception:\n\tpass\n"
	suppressed = "with contextlib.suppress(Exception):\n\twork()\n"
	passing = "try:\n\twork()\nexcept site.queue_timeout():\n\tundo()\n\traise\nexcept Exception:\n\tpass\n"
	narrow = "try:\n\twork()\nexcept ValueError:\n\tpass\nwith contextlib.suppress(KeyError):\n\twork()\n"

	assert findings(swallowing) == [(3, "except")]
	assert findings(bare) == [(3, "except")]
	assert findings(in_a_tuple) == [(3, "except")]
	assert findings(too_late) == [(3, "except")]
	assert findings(not_raised) == [(5, "except")]
	assert findings(suppressed) == [(1, "suppress")]
	assert findings(passing) == []
	assert findings(narrow) == []


def test_the_modules_on_the_way_of_a_run_are_the_ones_named_and_each_exists():
	names = [str(path.relative_to(APP)) for path in ON_THE_WAY]

	assert all(path.is_file() for path in ON_THE_WAY)
	for expected in ("sync/run.py", "sync/hooks.py", "sync/reconcile.py", "mapping/site.py"):
		assert expected in names


def test_every_broad_handler_on_the_way_of_a_run_lets_the_timeout_of_the_queue_pass_first():
	swallowed = {
		str(path.relative_to(APP)): found for path in ON_THE_WAY if (found := findings(path.read_text()))
	}

	assert swallowed == {}
