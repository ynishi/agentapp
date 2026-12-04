---
id: "01a23e9e-6d98-71b1-941e-4bb2e1c5772e"
key: "REQ-4"
grounds: ["F-1"]
title: "Stdout carries exactly one JSON object per run"
---
Whatever a command prints, and whether the run succeeds, is refused or fails, standard output holds one JSON object (the envelope): the status, the actor, the text the command wrote, its data, the state change, the allowed next steps, an error with a fix when there is one, and the number of the ledger record. A caller parses one value and never has to separate it from other output. The exit code follows the status.
