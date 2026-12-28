"""The keys that tie a stored record to the provider, the instance and the connection it came from.

An id of Kimai says nothing by itself: two instances count their records from 1 each, and another provider counts on
its own. So a Timesheet is found again by the provider, the instance and the id of its entry, and a mapping by the
connection, the kind and the id. Two connections may lead to the same instance; its entries are then the same entries
for both, which is why the key of an entry names the instance, while each connection keeps mappings of its own.

The module is pure, standard library only, so it is tested without a bench."""

import hashlib
import urllib.parse

from stempelwerk.kimai.client import KimaiError, normalise_base_url

KIMAI = "Kimai"
_DEFAULT_PORTS = {None, 80, 443}


def entry_key(provider: str, instance_id: str, entry_id: int) -> str:
	"""The key of a time entry, the same whichever connection reads it."""
	return f"{_part(provider)}:{_part(instance_id)}:{_id(entry_id)}"


def mapping_key(connection_id: str, kind: str, kimai_id: int) -> str:
	"""The key of a mapping: one per connection, kind and id."""
	return f"{_part(connection_id)}:{_part(kind)}:{_id(kimai_id)}"


def release_key(provider: str, company: str, doctype: str, name: str) -> str:
	"""The key of the release of a record for a connection. A checksum, as the names of a company and of a record may
	each be as long as an indexed column. The line break keeps the parts apart; no name holds one."""
	text = "\n".join(_part(part) for part in (provider, company, doctype, name))
	return hashlib.sha256(text.encode()).hexdigest()[:40]


def same_instance(first: str | None, second: str | None) -> bool:
	"""Whether two addresses lead to the same instance: the same host, port and path, whatever the case, a default
	port written out, a trailing slash, an `/api` at the end or http in place of https. An address that cannot be read
	is no instance, so it equals none. Two host names of one server cannot be told from the addresses alone."""
	place = _place(first)
	return place is not None and place == _place(second)


def _place(address: str | None) -> tuple[str, int | None, str] | None:
	try:
		parts = urllib.parse.urlsplit(normalise_base_url((address or "").strip()))
		port = parts.port
	except KimaiError, ValueError:
		return None
	return (
		(parts.hostname or "").rstrip("."),
		None if port in _DEFAULT_PORTS else port,
		parts.path.rstrip("/"),
	)


def _part(value: str) -> str:
	if not isinstance(value, str) or not value.strip():
		raise ValueError(f"a key needs every part, got {value!r}")
	return value


def _id(value: int) -> int:
	if type(value) is not int or value < 1:
		raise ValueError(f"an id must be a positive whole number, got {value!r}")
	return value
