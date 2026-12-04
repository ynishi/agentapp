---
id: "01a23e9e-6d98-71b1-941e-4bbae3daec2e"
key: "DEC-6"
rejected: ["Vendor or subclass Django itself: it is a large dependency, the project allows only the standard library, and its behaviour is not ours to change", "Name the framework's classes and modules after Django: it would suggest an affiliation that does not exist"]
revisit: "If Django changes the documented behaviour of management commands in a way agents will follow."
serves: ["REQ-5"]
title: "Follow Django's documented behaviour, copy none of its code, and keep its name out of ours"
---
The behaviour of management commands is taken from Django's public documentation and checked against it. The code is written anew, so nothing of Django's source is copied. Names in this project do not contain "Django"; the documentation says that the shape follows Django's.
