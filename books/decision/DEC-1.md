---
id: "01a23e9e-6d98-71b1-941e-4bb5a4c09a11"
key: "DEC-1"
rejected: ["Keep a separate state file next to the ledger, updated on each transition: the two can disagree after a crash or a hand edit, and then there are two answers to what the state is"]
revisit: "If folding the ledger makes a run noticeably slow (a status call taking over 200 ms on the sample app), consider a cache that is rebuilt from the ledger and never trusted over it."
serves: ["REQ-2"]
title: "Do not store state; fold it from the ledger on every run"
---
The current state of a subject is the result of applying its ledger records in order. Nothing else holds it, so a state that contradicts the record cannot be made.
