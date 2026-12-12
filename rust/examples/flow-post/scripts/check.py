"""Check a post, and note the hash of the text that passed.

Usage: check.py

The post is posts/<id>.md, with the id from AGENTAPP_FLOW_SUBJECT. A post that
is not ready ends the script with 1: flow records a failed run, and the post
stays a draft. The hash goes to posts/<id>.checked, which publish.py reads.
"""

import hashlib
import os
import sys
from pathlib import Path

MIN_WORDS = 20


def problems_of(text: str) -> list[str]:
    lines = text.splitlines()
    found = []
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        found.append("the first line is not a title ('# <title>')")
    if "TODO" in text:
        found.append("a TODO is left in the text")
    words = len(" ".join(lines[1:]).split())
    if words < MIN_WORDS:
        found.append(f"the body has {words} words, and a post needs {MIN_WORDS}")
    return found


def main() -> int:
    subject = os.environ["AGENTAPP_FLOW_SUBJECT"]
    path = Path("posts") / f"{subject}.md"
    if not path.is_file():
        print(f"{path} is not there")
        return 1
    data = path.read_bytes()
    found = problems_of(data.decode("utf-8", errors="replace"))
    if found:
        print(f"{path} is not ready:")
        for problem in found:
            print(f"- {problem}")
        return 1
    digest = hashlib.sha256(data).hexdigest()
    path.with_suffix(".checked").write_text(digest + "\n", encoding="utf-8")
    print(f"{path} passed the check (sha256 {digest[:12]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
