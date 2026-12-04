---
id: "01a23e9e-6d98-71b1-941e-4baf79c6feef"
key: "REQ-1"
grounds: ["F-1", "F-2"]
title: "Every run leaves exactly one ledger record, whatever its outcome"
---
A command run that succeeds, one that is refused because a transition is not allowed, and one that fails each append exactly one record to the app's ledger. The two run-less invocations, `--help` and `--version`, run no command and leave none. A ledger that cannot be read or fails its integrity check stops every command except the one that verifies it, and says so.
