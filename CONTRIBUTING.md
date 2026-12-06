# Contributing

Conventions for changes to this repository, for humans and coding agents alike.
The disclosure policy in [PUBLIC_DEVELOPMENT.md](PUBLIC_DEVELOPMENT.md) outranks
this file. This file states what the repository decides, and only that.

## The loop

```text
books (pending) -> implement -> just check -> review locally (blind)
                -> judge approve -> commit
```

Once the repository has a remote, work happens on a branch cut from a freshly
fetched `origin/main` rather than on `main`, and the change is handed over as a
pull request; an agent hands over the push and pull-request commands and does
not run them.

## Verification

`just check` is the definition of green:

- `just test` runs both suites: the Python one with `python3 -I python/test.py`
  and the Rust one with `cargo test --manifest-path rust/Cargo.toml`. Each suite
  must finish in under 10 seconds (not counting the Rust build); 5 minutes is a hard ceiling. A slower run is
  a defect: measure per-test time and fix the slow ones (shared fixtures,
  in-memory ledgers, no subprocess-heavy setup) instead of raising a timeout.
- `just books` runs `whyshelf check`, `whyshelf fmt --check` and
  `whyshelf stale --exit-code`, so the books are sound, in their one form, and
  every approval in them still holds. Pending documents are not stale, but
  `stale --exit-code` fails while any approval has gone stale.

A change to the site (`site/`) also owes `just site-check`: the site builds, and
its words pass Vale. It is a separate gate and is not part of `just check`; the
`site` job of the `check` workflow runs it.

Report what was actually run. "I did not verify X" is a usable report; a green
claim resting on a recipe nobody ran is not.

## Commits

```text
<subject: what changed, one line>

<prose: the problem, why this change and not the alternative, what it cost.>

Verified: <the recipes actually run, and their outcome>
```

- No AI attribution of any kind: no `Co-Authored-By`, no "Generated with", no
  `Signed-off-by`.
- Formatting-only changes go in their own commits, apart from behaviour changes.
- Never commit working notes, local agent state, or the runtime state
  directory of an app; `.gitignore` names them. If a commit needs `git add -f`, stop:
  something is filed wrong.

## Review

Review every change locally before it goes up, by a person or by an AI agent
other than the one that wrote it. Ask of every diff:

1. Does it do what it set out to do?
2. May everything in it be published?
   ([PUBLIC_DEVELOPMENT.md](PUBLIC_DEVELOPMENT.md#agent-publication-check))
3. Are the comments and docstrings beside the code still true?
4. Is every sentence of the books it touches true of the code?
5. Does it keep the layers of [AGENTS.md](AGENTS.md) (the domain stays pure)?

Review blind: give the reviewer the branch, not a summary of the change. The
reviewer starts from `whyshelf status`, `stale` and `check`, then reads the
documents the change touches and the code they point to.

## Working with the books

Requirements, decisions and verifications are whyshelf books: Markdown
documents under `books/`, declared in `.whyshelf/books.toml`. Write them in
public-safe, self-contained English.

- The chain is `finding <- requirement <- decision <- verification`. A change
  goes through the books before the code: add or edit documents (all pending),
  implement, run `just check`, review, then approve.
- A decision names the alternative it rejected and says in `revisit` when to look
  at it again. A verification names the test that checks it in `tests`, by path
  (the `file` space: there is no Python-test space, so a test is named by its
  file). A path that does not exist yet is allowed while the test is planned;
  `whyshelf check` warns about it until the file is written.
- Write a document with `whyshelf new <book> --title <text> <entry>=<value>`;
  put a hand-edited one back in form with `whyshelf fmt`.
- Approving is a human act: `whyshelf judge approve`, with a reason that names
  the review. An agent leaves documents pending and says so.
- A bug against a promise the books already make needs no new requirement:
  add a finding, ground the requirement it breaks on it, correct the decision,
  and extend the verification's tests.

## Known limitations of the prototype

These are deliberate in the prototype. They are stated here so that nobody
mistakes them for guarantees, and they are out of scope for security reports.

- **The actor is self-declared.** Whoever runs a command says whether the actor
  is an ai or a human. There is no authentication, so a caller that claims to be
  human can take a step reserved for a human. Stopping that is the job of
  whatever hosts the agent, not of this prototype.
- **The emitted hook is not a trust boundary.** The hook that `emit hook` writes
  works only inside Claude Code, and it reads the text of a Bash command, so a
  caller that means to get around it can. It does not see `bash -c "..."` or
  `eval "..."`, a `$(...)` that builds the actor value (it denies any value
  with `$` or a backtick instead of reading it), a variable that points at the
  entry script, the entry script called through a symlink or a copy of another
  name (it matches the file name of the resolved entry), the entry script run
  from Python code (`python3 -c` with `runpy`), another script that is written and then run, `env -S '...'`, or assignments
  after `nohup`, `sudo`, `timeout`, `nice` or `xargs`; a human-only command run
  behind those is still caught by the check on the entry script. It also blocks
  too much in one case: a heredoc line that starts with the actor assignment, or
  with the entry script and a human-only command, is read as a command and
  denied.
- **A context hook trusts the word of the command it runs.** The hooks that
  `emit hook --event SessionStart` and `--event UserPromptSubmit` write run one
  command of the app, which must say it only reads (`@for_ai(reads=True)`).
  That is a promise by the command's author: the framework does not check that
  the command writes nothing but the line of the ledger every run leaves, so a
  command that says it reads and writes can be run by a hook. The hook runs
  the command as `ai:hook`, and its run is recorded and takes the ledger's lock
  like any other (`UserPromptSubmit` once for every prompt); when the lock is
  not free in time the text is not added. The command's text goes to the
  agent's context as it is, cut to a limit (10000 characters by default), and
  anything it holds is as readable to the agent as the ledger is.
- **The app hashes its own version.** The ledger records a hash of the app's
  source so that a change of version is visible, but the app computes that hash
  itself; a rewritten app could report a false one.
- **The hash chain detects tampering; it does not prevent it.** A reader can
  tell that a record was changed or removed, but anyone who can write the ledger
  file can rebuild the whole chain.
