# `check` is the definition of green.

set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

# Everything a change owes before it is handed over.
check: test books

# The whole suite, with the interpreter's isolated mode (`-I` leaves the current
# directory off `sys.path`, so the runner puts `pylib/` there itself).
test:
    python3 -I scripts/test.py

# The repository's own books are sound, every document is in the one form, and
# every approval in them still holds. The answer is printed only when it fails
# the recipe.
books:
    @out="$(whyshelf --root . check)" || { printf '%s\n' "$out"; exit 1; }
    @out="$(whyshelf --root . fmt --check)" || { printf '%s\n' "$out"; exit 1; }
    @out="$(whyshelf --root . stale --exit-code)" || { printf '%s\n' "$out"; exit 1; }
