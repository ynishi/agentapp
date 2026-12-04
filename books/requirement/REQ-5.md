---
id: "01a23e9e-6d98-71b1-941e-4bb3e3d6234f"
key: "REQ-5"
grounds: ["F-1"]
title: "A command written only in Django's documented form runs unchanged"
---
A command module that uses only what Django documents for management commands (the `Command` class, `help`, `add_arguments`, `handle`, `self.stdout.write`, a returned string, `CommandError`) runs here without edits, apart from the import path. Its output is carried in the envelope's `text`, and the run is recorded like any other.
