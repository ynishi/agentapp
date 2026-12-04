---
id: "01a23e9e-6d98-71b1-941e-4bbb0a6bbfad"
key: "DEC-7"
rejected: ["Let `self.stdout` write straight to the terminal and print the envelope after it: the caller would have to split text from JSON"]
revisit: "If streaming long output becomes necessary."
serves: ["REQ-4", "REQ-5"]
title: "Capture what a command writes and return it inside the envelope"
---
`self.stdout.write` and a returned string are collected and placed in the envelope's `text`. A command written for Django prints nothing of its own to standard output. A dict can be returned only by a command marked with `for_ai`; an unmarked command that returns anything but a string is unusable, and the error says to add the marker.
