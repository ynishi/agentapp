"""Run the whole test suite: `python3 -I scripts/test.py`.

`-I` keeps the current directory off `sys.path`, so this script finds `pylib/`
from its own location and puts it there before discovering the tests.
"""

import sys
import unittest
from pathlib import Path

PYLIB = Path(__file__).resolve().parent.parent / "pylib"


def main() -> int:
    sys.path.insert(0, str(PYLIB))
    suite = unittest.defaultTestLoader.discover(
        start_dir=str(PYLIB / "tests"), top_level_dir=str(PYLIB)
    )
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
