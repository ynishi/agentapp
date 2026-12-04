---
id: "01a23e9e-6d98-71b1-941e-4bb67e4f2673"
key: "DEC-2"
rejected: ["SQLite from the standard library: the database gives atomic writes, but the file is binary, cannot be read or diffed by a person or an agent, and the hash chain would still have to be kept by hand. Storage stays behind a port, so it can be swapped later"]
revisit: "If a chain break caused by concurrent writers is ever seen, or the ledger grows too large to read on each run."
serves: ["REQ-1"]
title: "Keep the ledger as an append-only JSONL file with a hash chain, guarded by a file lock"
---
One record is one JSON line holding the hash of the previous record, written in a single write and flushed to disk. Reading, judging and appending happen inside one exclusive lock (`fcntl.flock`). A last line that is cut short makes the ledger unusable; it is never silently dropped. A person can read the file and see changes in a diff.
