"""List the post files: id, word count and title. Changes nothing.

Usage: posts.py

The states of the posts are flow's to tell (`flow status`); this lists what
is in posts/.
"""

import sys
from pathlib import Path


def main() -> int:
    paths = sorted(Path("posts").glob("*.md"))
    if not paths:
        print("no post files yet: flow draft <title>")
        return 0
    for path in paths:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        title = lines[0][2:].strip() if lines and lines[0].startswith("# ") else "(no title)"
        words = len(" ".join(lines[1:]).split())
        print(f"{path.stem}  {words:4d} words  {title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
