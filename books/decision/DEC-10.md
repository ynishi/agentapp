---
id: "01a23efd-64b2-76ef-ad89-fa66e9623be2"
key: "DEC-10"
rejected: ["Add the required options to the command string with placeholders: the reader could not tell a value from a place to fill, and every tool that reads it would parse it again", "Keep the command line in the domain's next step: how a command is written on a command line is the command-line layer's knowledge, not the state machine's"]
revisit: "If a command needs an argument shape the line cannot express (several values to one option, a required group of options)."
serves: ["REQ-3"]
title: "Carry each next step as a command line with the arguments left to fill, and a line to hand to a person for a step that needs one"
---
A next step in the domain carries only the transition, the subject, who may take it and why it is refused. The command-line layer writes it out: `argv` lists the command and its arguments in order, each a value or an object naming the argument to fill (`{"slot": "reason"}`), `params` describes every argument (positional or option, required, takes a value, help, choices), and a step that needs a person also carries `hand_off`, one line a person can paste: it changes to the project directory, names the person as the actor with the name left to fill, and runs the app's entry script with the command. The existing `command` text is kept as it was. One function builds the command line from the command's own arguments, and one module writes the whole envelope, so the run, `status` and `schema` give the same form.
