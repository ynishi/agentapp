import sys
import unittest


class PlaceholderTest(unittest.TestCase):
    """Keeps `just test` meaningful until the first real tests exist."""

    def test_python_is_new_enough(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 11))


if __name__ == "__main__":
    unittest.main()
