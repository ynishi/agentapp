---
id: "01a23e9e-6d98-71b1-941e-4bbc6273ca2b"
key: "DEC-8"
rejected: ["One marker per kind of feature (one for transitions, one for data, one for state): more names to learn and to search for, with no gain"]
revisit: "If agents often forget the marker on commands that need it."
serves: ["REQ-6"]
title: "Make the two names for_ai and self.ai the whole of the framework's own surface on a command"
---
Anything beyond Django's form is reached through the decorator `for_ai` or the attribute `self.ai`. A test that an unmarked command returning a dict is refused keeps the marker honest.
