# `check` is the definition of green.

set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

# Everything a change owes before it is handed over.
check: test books

# Both implementations' suites.
test: test-python test-rust

# The Python suite, with the interpreter's isolated mode (`-I` leaves the current
# directory off `sys.path`, so the runner puts `python/` there itself).
test-python:
    python3 -I python/test.py

# The Rust prototype's suite (it reads the same goldens as the Python one).
test-rust:
    cargo test --manifest-path rust/Cargo.toml

# The repository's own books are sound, every document is in the one form, and
# every approval in them still holds. The answer is printed only when it fails
# the recipe.
books:
    @out="$(whyshelf --root . check)" || { printf '%s\n' "$out"; exit 1; }
    @out="$(whyshelf --root . fmt --check)" || { printf '%s\n' "$out"; exit 1; }
    @out="$(whyshelf --root . stale --exit-code)" || { printf '%s\n' "$out"; exit 1; }

# The site (site/, Hugo and Hextra). The tool versions are in site/.hugo-version
# and site/.vale-version; a recipe stops when the tool on the path differs.
# Its gate, `site-check`, is run by the job `site` of the workflow `check`. It is
# not part of `check`.
[private]
site-tools-check tool:
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{tool}}" in
        hugo)
            want="$(tr -d '[:space:]' < site/.hugo-version)"
            have="$(hugo version)"
            # A release binary prints "hugo v<version>-<commit>+extended ...";
            # a build from source, as Homebrew's, has no commit.
            case "$have" in "hugo v$want"[-+\ ]*) ;; *) echo "site: site/.hugo-version says $want, but 'hugo version' says: $have" >&2; exit 1;; esac ;;
        vale)
            want="$(tr -d '[:space:]' < site/.vale-version)"
            have="$(vale --version)"
            case "$have" in *" $want") ;; *) echo "site: site/.vale-version says $want, but 'vale --version' says: $have" >&2; exit 1;; esac ;;
        *)
            echo "site: no version check for the tool '{{tool}}'" >&2; exit 1 ;;
    esac

# Serve the site on this machine, with drafts and live reload.
site-serve: (site-tools-check "hugo")
    cd site && HUGO_ENVIRONMENT=development hugo server --buildDrafts

# Build the site into site/public. The one way to make the site's output: the
# gate and the deploy both run it, and differ only in base_url. Hextra lets
# search engines index the pages only in the production environment, so it is
# set here rather than left to the caller's environment.
site-build $base_url="": (site-tools-check "hugo")
    #!/usr/bin/env bash
    set -euo pipefail
    cd site
    export HUGO_ENVIRONMENT=production
    if [ -n "$base_url" ]; then
        hugo --gc --minify --baseURL "$base_url"
    else
        hugo --gc --minify
    fi

# Vale on the site's pages and on the writing rules.
site-lint: (site-tools-check "vale")
    cd site && vale sync && vale content WRITING.md

# The site's gate: it builds, and its words pass Vale.
site-check: site-build site-lint
