---
id: "01a23f49-645d-7151-98fe-4daa237cb990"
key: "DEC-14"
rejected: ["Write a skill and a hook by hand for each app: they drift from the machine and the commands, and the rule of what only a person may do is copied by hand", "Emit only the contract as JSON and leave skills and hooks to outside tools: each user rewrites them, and the repo does not work on its own once published"]
revisit: "If an agent host other than Claude Code needs a hook, if the hook's reading of shell text proves too easy to get around in practice, or if emit needs to write files itself."
serves: ["REQ-3", "REQ-4"]
title: "One typed contract of what an app offers feeds guide, the envelope's hand-off and what emit writes"
---
The framework builds one typed description of an app from what it already declares: states and transitions in work order, the command line of each transition and of each other command, who may take each transition, and how to set the actor. Whether a transition is for a person only is decided in one place in the domain, and whether a line can be handed to a person (it needs a launch and a command) in one place in the contract; the envelope's next steps use the same decision, and the wire is unchanged. `guide` returns this description as data. The built-in `emit` renders it as an Agent Skills SKILL.md, a section for AGENTS.md, or a Claude Code PreToolUse hook script that denies a Bash command claiming a human actor or running a human-only command of the app, with the line to hand to a person in the reason, and denies what it cannot read. `emit` writes no files and settings.json is left to the person; the hook is not a trust boundary, and what it does not see is listed in CONTRIBUTING.
