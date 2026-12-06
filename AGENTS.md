# agentapp — pointers for coding agents

- What the project is, its status and layout: [README.md](README.md)
- Disclosure policy — read before anything ships:
  [PUBLIC_DEVELOPMENT.md](PUBLIC_DEVELOPMENT.md)
- Commit, review and book conventions, and the known limitations:
  [CONTRIBUTING.md](CONTRIBUTING.md)
- Security reports: [SECURITY.md](SECURITY.md)
- Where documents live: requirements, decisions and verifications are whyshelf
  books under `books/` (declared in `.whyshelf/books.toml`); check them with
  `whyshelf check` and `whyshelf stale`. How a change goes through them:
  [CONTRIBUTING.md](CONTRIBUTING.md#working-with-the-books). Everything else is
  documented beside the code, in module docstrings.
- Languages: two implementations of the same contract, which both read the
  goldens in `conformance/golden/`.
  - `python/`: Python 3.11 or newer, standard library only, no install step. Run
    with `python3 -I`; `-I` leaves the current directory off `sys.path`, so entry
    scripts put `python/` there themselves. Tests are `unittest`.
  - `rust/`: a prototype crate (its Cargo.toml says so, and `publish = false`),
    meant to be vendored. Its domain is pure (std and anyhow
    only); the ledger's stored form and serde live in `adapter`.
- `just check` is green before a change is handed over
  ([CONTRIBUTING.md](CONTRIBUTING.md#verification) says what it covers). The
  whole test suite stays under 10 seconds; 5 minutes is the hard ceiling, and a
  slower run is a defect to fix, not to wait out.
- The project site is in `site/` (Hugo); how to build it and the rules for its
  text are in [site/README.md](site/README.md) and
  [site/WRITING.md](site/WRITING.md). A change to the site is checked with
  `just site-check`, which is not part of `just check`.
- Layers, in `python/agentapp/`:
  - `domain`: pure. It imports no `os`, `sys`, `time`, `datetime` or `pathlib`
    and does no I/O; time, paths and environment arrive as values.
  - `app`: use cases and the ports they need. Depends on `domain` only.
  - `infra`: adapters for the ports (ledger file, clock, hashing, actor).
  - `management`: the vocabulary of Django's management commands
    (`management/commands/<name>.py`, `class Command(BaseCommand)`, `handle()`).
    It translates that vocabulary into `domain` values in one place.
- Branches: once the repository has a remote, never work on `main`; one branch
  per change, cut from a freshly fetched `origin/main`, and review it locally
  before it goes up. Agents do not push, publish or open pull requests; they
  hand over the commands.
- Do not commit unless asked, and never write AI attribution into a commit
  message.
