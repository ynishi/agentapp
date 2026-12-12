"""Publish a post: copy it to public/, if it is the text that was checked.

Usage: publish.py

flow starts this script only for an approved post. What flow cannot see is
the file: a post edited after its check is not the text that was reviewed and
approved, so the script compares the hash check.py noted and ends with 4 when
they differ. The post then stays approved; `flow revise` takes it back.
"""

import hashlib
import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    subject = os.environ["AGENTAPP_FLOW_SUBJECT"]
    path = Path("posts") / f"{subject}.md"
    noted = path.with_suffix(".checked")
    if not path.is_file() or not noted.is_file():
        print(f"{path} or {noted} is not there: run flow revise {subject}, then check it again")
        return 4
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != noted.read_text(encoding="utf-8").strip():
        print(f"{path} changed after it was checked: run flow revise {subject}, then check it again")
        return 4
    target = Path("public") / path.name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(path, target)
    print(f"published {target} (sha256 {digest[:12]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
