---
id: "01a23f29-3ef7-71f6-b484-d10c2a3499b1"
key: "DEC-13"
rejected: ["Send a revised viewpoint back to proposed: an ai could take a viewpoint out of force on its own by revising it", "Let each read command decide from the state which check is in force: the same judgment in five places, and a reader that forgets a state drops a viewpoint under revision"]
revisit: "If a viewpoint needs more than one pending revision at a time, or reads need the history of who changed a viewpoint."
serves: ["REQ-2", "REQ-3"]
title: "In the viewpoint app, a revision waits beside the check in force until a human decides, and reads go through one view"
---
Revising an active viewpoint moves it to `revising`; its current check stays in force. Only a human leaves `revising`: `adopt` puts the revision in force, `decline` drops it and keeps the previous check, `retire` ends the viewpoint. A viewpoint is read as one of Proposed, Active, Revising, Rejected, Retired or Unreadable, derived in one place from the subject's steps; `check` always means the check in force, and which viewpoints are in force is decided in one place. A viewpoint that cannot be read (written before transitions kept fields, or a ledger that does not fit) is a value with the reason and what to do, so it does not stop the reading of the others. The read commands `list`, `show`, `checklist`, `search` and `stats` read only this view, never the records.
