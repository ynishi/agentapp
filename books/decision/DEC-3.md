---
id: "01a23e9e-6d98-71b1-941e-4bb78b79d100"
key: "DEC-3"
rejected: ["Let `call_command` run a command directly and record nothing, as Django does: a program calling a command would bypass the audit and the transition rules"]
revisit: "If the single path makes the whole test suite approach its time limit."
serves: ["REQ-1"]
title: "One execution path for every run, including call_command"
---
The command line, `call_command` and the programmatic `run_command` all go through one function that takes the lock, checks the ledger, decides, calls `handle()` and appends the record. There is no second way to run a command, so there is no unrecorded one.
