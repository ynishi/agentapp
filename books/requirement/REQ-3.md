---
id: "01a23e9e-6d98-71b1-941e-4bb181223a39"
key: "REQ-3"
grounds: ["F-2", "F-3"]
title: "A transition reserved for a human is refused for an ai actor, and the output says what to do next"
---
When the actor is an ai and the command would make a transition that needs a human, the command is refused and does not run. The refusal is recorded (REQ-1). The output names the transition that is allowed next and who may take it, so an agent can follow it instead of working around it. An actor is an ai unless a human is stated.
