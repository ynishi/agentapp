---
id: "01a23f29-3ef7-71f6-b484-d10b73174c48"
key: "DEC-12"
rejected: ["Keep only the last value of each kept field on a subject: a value that a later transition proposes looks the same as one in force, and the app cannot tell them apart", "Declare in the machine how a transition stages, commits or discards fields: it brings one app's notion of a pending revision into the framework, used by one app only"]
revisit: "If an app needs subject ids of another shape than <prefix>-<n>, or the steps of long-lived subjects make the fold slow."
serves: ["REQ-2", "REQ-6"]
title: "A subject carries its applied steps, and the next id of a subject is decided in one place"
---
A subject folded from the ledger carries its id, its state and its applied steps in order; each step is a transition record without the subject (transition, states before and after, kept fields). The framework says what happened; what a kept value means (for example, which check is in force) is decided by the app from the steps. The shape of a numbered id (`<prefix>-<n>`, n a positive integer without leading zeros) and the next id (the largest n plus one) are decided in one place, and a running command asks for it as `self.ai.next_id(prefix)` instead of counting records. A subject id is one non-empty value: discovery refuses a subject argument parsed into a list, a call that passes a collection is unusable, and a command that moves an existing subject, called with no id or an empty one, is unusable with an error that asks for the id (by its flag) and offers no next steps.
