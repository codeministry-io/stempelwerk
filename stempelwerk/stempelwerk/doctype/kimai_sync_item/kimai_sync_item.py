"""One note of the master data sync: a customer, project or activity type of ERPNext that waits to be sent to Kimai.

A hook writes the note in the transaction that saves the record (stempelwerk.sync.hooks); nothing is sent to Kimai
there. The note names its record as plain text and holds no link, so it never stands in the way of renaming or
deleting the record.

There is one note per connection, kind and record, and the database itself holds that: the name of a note is a
checksum of the three,
and the name is the primary key of the table. The record's own name cannot be part of it as it is, since a name in
ERPNext may be as long as the key may be (140 characters, the length of the column `name`).

A note that asks to hide a record of Kimai (the action Hide) is written when a mapped record is deleted in ERPNext
(stempelwerk.sync.hooks.on_trash). It carries the Kimai id, since the mapping that held it is removed with the
record, and the name the record had, for the log alone; it is named after the kind and the Kimai id.

A note counts the saves of its record that came after the one that wrote it (`changes`). A run reads the number
with the note and takes the note away only while the number is the same: a record saved while the run was sending it
keeps its note, since Kimai got the values from before that save.

Only a System Manager reads the notes. They hold the names of customers and projects whatever the reader may see of
those, and the sync is the administrator's matter like the settings that switch it on. Nobody writes a note by hand:
the DocType grants no role the right to create, change or delete one, a note made by hand would send a record to
Kimai past the switch of its kind, and a deleted one would leave a record unsent without a trace."""

import hashlib

from frappe.model.document import Document

DOCTYPE = "Kimai Sync Item"
UPSERT = "Upsert"
HIDE = "Hide"
PENDING = "Pending"
REFUSED = "Refused"


def name_of(connection_id: str, kind: str, record: str) -> str:
	"""The name of the note of a record: the same for the same connection, kind and record, so a second note of the same record
	meets the first one's primary key. The line break separates the parts; neither an id nor a kind holds one."""
	return hashlib.sha256(f"{connection_id}\n{kind}\n{record}".encode()).hexdigest()[:40]


def hide_name_of(connection_id: str, kind: str, kimai_id: int) -> str:
	"""The name of the note that asks to hide a record of Kimai: the same for the same connection, kind and Kimai id, so a
	record of Kimai is noted to be hidden once. It is not the name of the note of a record of ERPNext: the record
	this note is about is deleted, and one made later under its name has a note of its own."""
	return hashlib.sha256(f"{connection_id}\n{kind}\n{HIDE}\n{int(kimai_id)}".encode()).hexdigest()[:40]


class KimaiSyncItem(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		action: DF.Literal["Upsert", "Hide"]
		changes: DF.Int
		company: DF.Data | None
		connection_id: DF.Data | None
		error_code: DF.Data | None
		kimai_id: DF.Int
		kind: DF.Literal["Customer", "Project", "Activity"]
		provider: DF.Data | None
		record: DF.Data
		sent_fingerprint: DF.Data | None
		state: DF.Literal["Pending", "Refused"]
	# end: auto-generated types

	def autoname(self):
		if self.action == HIDE:
			self.name = hide_name_of(self.connection_id, self.kind, self.kimai_id)
		else:
			self.name = name_of(self.connection_id, self.kind, self.record)
