"""SourceHasher adapter: SHA-256 over the framework's and the app's ``.py`` files."""

from __future__ import annotations

import hashlib
from pathlib import Path


def python_files(root: Path) -> list[Path]:
    """The ``.py`` files under ``root``, sorted by relative path, no ``__pycache__``."""
    found = (
        path for path in root.rglob("*.py")
        if "__pycache__" not in path.relative_to(root).parts
    )
    return sorted(found, key=lambda path: path.relative_to(root).as_posix())


class DirectoryHasher:
    """Hashes each root's files as (label, relative path, bytes), in the given order."""

    def __init__(self, roots: tuple[tuple[str, Path], ...]) -> None:
        self.roots = roots

    def app_version(self) -> str:
        digest = hashlib.sha256()
        for label, root in self.roots:
            for path in python_files(root):
                rel = path.relative_to(root).as_posix()
                for part in (label.encode(), rel.encode(), path.read_bytes()):
                    digest.update(len(part).to_bytes(8, "big"))
                    digest.update(part)
        return digest.hexdigest()
