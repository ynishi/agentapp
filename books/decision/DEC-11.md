---
id: "01a23f12-7207-755d-8499-f606aa888a9b"
key: "DEC-11"
rejected: ["Parse a record's raw arguments again with the command's parser whenever a command reads it: a later change to the command's arguments would misread older records, and every reading command would parse again", "Keep subject content in a file beside the ledger: state and content would be stored apart from the history they come from"]
revisit: "If folding the whole ledger on each run becomes slow, or a transition needs to keep a value that is not a scalar."
serves: ["REQ-2", "REQ-6"]
title: "Keep what a transition decided in its ledger record, and fold the records into subjects in one place"
---
A command tied to a transition names the arguments its transition keeps (`for_ai(keeps=(...))`). Only required arguments that take one value (not a list, as `nargs` or `append` give) may be named, and the commands of one transition must name the same ones; discovery refuses anything else. The run writes the parsed values into the transition's record as `fields` (a record with none is written as before, so older records still verify). Whether a value may be kept is decided in one place: strings, integers, booleans and finite floats. `project` folds the applied transitions into subjects, each with its state and its applied steps in order (the latest value of every kept field is derived from the steps as `last_kept`; what a value means is left to the app), and is the only fold: the state of one subject and the list of subjects are read from it. A running command reads the result as `self.ai.subjects`.
