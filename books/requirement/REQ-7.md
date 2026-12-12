---
id: "01a26ad6-c3ce-736d-b892-d9423de779c4"
key: "REQ-7"
grounds: ["F-4"]
title: "A project's existing scripts run behind a state machine without being rewritten"
---
A project declares its steps in one file: the script each step starts, the states it may be taken in, the state it leads to and who may take it. A step that the subject's state does not allow, or that is not for the actor, is refused before its script starts, and the answer lists the steps that are allowed. A script that fails does not move the state. Every run leaves one ledger record, as any run of the framework does. The scripts stay as they are, in whatever language they are written, and the project writes no code for the framework.
