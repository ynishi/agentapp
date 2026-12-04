---
id: "01a23e9e-6d98-71b1-941e-4bb40690e8eb"
key: "REQ-6"
grounds: ["F-1"]
title: "Framework-specific features are gathered under two names, for_ai and self.ai"
---
Everything the framework adds to the Django form is reached through `for_ai` (the marker on a command that ties it to a transition and lets it return a dict) or `self.ai` (what a running command may read: the actor, the state, the records). A search for those two names finds every place a command uses a framework-specific feature, and a command that uses neither is plain Django.
