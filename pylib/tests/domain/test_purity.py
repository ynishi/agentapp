import ast
import unittest
from pathlib import Path

DOMAIN = Path(__file__).resolve().parents[2] / "agentapp" / "domain"
FORBIDDEN = {
    "os", "sys", "time", "datetime", "pathlib", "subprocess", "fcntl", "random",
    "agentapp.app", "agentapp.infra", "agentapp.management",
}


def imported_modules(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def is_forbidden(name: str) -> bool:
    return any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN)


class PurityTest(unittest.TestCase):
    def test_domain_modules_import_nothing_impure(self) -> None:
        files = sorted(DOMAIN.glob("*.py"))
        self.assertGreaterEqual(len(files), 5)
        for path in files:
            bad = {n for n in imported_modules(path.read_text()) if is_forbidden(n)}
            self.assertEqual(bad, set(), f"{path.name} imports {sorted(bad)}")

    def test_checker_catches_a_forbidden_import(self) -> None:
        found = imported_modules("import os\nfrom agentapp.infra import x\n")
        self.assertEqual(found, {"os", "agentapp.infra", "agentapp.infra.x"})
        self.assertTrue(all(is_forbidden(n) for n in found))
        self.assertFalse(is_forbidden("agentapp.domain.actor"))


if __name__ == "__main__":
    unittest.main()
