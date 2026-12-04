---
id: "01a23e9e-6d98-71b1-941e-4bb94272a0a8"
key: "DEC-5"
rejected: ["Allow an app command to replace a built-in of the same name, as Django does: an app could replace the audit commands and so hide what the ledger says"]
revisit: "If this difference from Django makes agents write commands that fail on a name clash more often than the protection is worth."
serves: ["REQ-1", "REQ-5"]
title: "Built-in commands cannot be overridden by an app"
---
An app command with the name of a built-in (`init`, `status`, `guide`, `schema`, `audit`, `emit`) makes the run unusable at start-up, with a message that says to rename it.
