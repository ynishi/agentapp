---
id: "01a23e9e-6d98-71b1-941e-4bbd5707eced"
key: "DEC-9"
rejected: ["Let each command write its own hint: hints drift from the machine and one forgotten command leaves an agent without a next step"]
revisit: "If the derived steps are too coarse for the agents that read them."
serves: ["REQ-3"]
title: "Derive the next step from the state after the run, not from text written per command"
---
After a run the state machine lists the transitions available from the new state, who may take each, and the command bound to it. The envelope carries that list; a transition that needs a human is shown as not allowed for an ai, with the reason.
