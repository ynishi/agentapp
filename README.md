# agentapp

A prototype of a command-line framework for AI agents: the AI uses the commands, and a human approves (signs off).

Commands are written in the shape of Django's management commands (`management/commands/<name>.py`, `class Command(BaseCommand)`, `handle()`), so an agent can write them from what it already knows. What the framework adds is its own: one JSON envelope on stdout per run, a state machine per app with transitions some of which need a human, an append-only JSONL ledger with a hash chain and a file lock, and state that is derived from the ledger and never stored.

## Status

Prototype, and not yet usable. The repository holds its skeleton and the books that state what the prototype is meant to do; the framework itself is not written. Nothing here is stable, and the known limitations are listed in [CONTRIBUTING.md](CONTRIBUTING.md#known-limitations-of-the-prototype).

## Layout

```text
pylib/agentapp/   the framework (not written yet)
pylib/plan/       a sample app (not written yet)
pylib/tests/      tests, run with unittest
scripts/test.py   the test runner
books/            requirements, decisions and verifications (whyshelf books)
.whyshelf/        the declaration of the books
```

It needs Python 3.11 or newer and the standard library only. It is not a pip package and has no install step: an entry script puts `pylib/` on `sys.path` itself, and everything runs with `python3 -I`.

## Running the tests

```sh
just test     # python3 -I scripts/test.py
just check    # the tests, and the checks of the books (needs whyshelf)
```

## License

MIT OR Apache-2.0, at your option: see [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
