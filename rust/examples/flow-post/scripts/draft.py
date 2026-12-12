"""Start a post: write posts/<id>.md with its title and a line to replace.

Usage: draft.py <title words...>

flow gives the id of the new post in AGENTAPP_FLOW_SUBJECT. A run that ends
with a status other than 0 makes no post.
"""

import os
import sys
from pathlib import Path


def main() -> int:
    subject = os.environ["AGENTAPP_FLOW_SUBJECT"]
    title = " ".join(sys.argv[1:]).strip()
    if not title:
        print("give the title after the step: flow draft <title>")
        return 2
    path = Path("posts") / f"{subject}.md"
    if path.exists():
        print(f"{path} is already there: move it away, then draft again")
        return 3
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"# {title}\n\nTODO: write the post here.\n", encoding="utf-8")
    print(f"wrote {path}: edit it, then run: flow check {subject}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
