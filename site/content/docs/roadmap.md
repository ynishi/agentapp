---
title: Roadmap
weight: 9
---

This page says what agentapp has now and what the project may do next. It gives no dates. A next step is a direction, not a promise.

## What exists now

- Two implementations of the same framework, Python in `python/` and a Rust prototype in `rust/`. They print the same [envelope](../envelope) and write the same [ledger](../ledger) lines, and both read the same golden files.
- Two sample apps, `plan` and `viewpoint`, in both implementations.
- The built-in commands, including `emit`, which writes a skill, a section for `AGENTS.md` or a hook from the app's contract.
- In the Rust implementation, a scaffold: `agentapp new` writes an app and `agentapp add` adds a command. See [the Rust implementation](../rust).
- In the Rust implementation, an `approver` for a transition: a named agent, or any actor other than the one who took an earlier step. See [who approves a step](../rust#who-approves-a-step). The Python implementation does not have it yet.
- In the Rust implementation, `flow`: a program that runs the scripts a project already has behind a state machine, from one file. See [run your scripts with flow](../flow). The Python implementation does not have it.

## What comes next

### A daemon that owns the ledger

Today each run starts a process, reads the whole ledger and appends one record. That repeats for every call. Hooks, and agents that call the framework all the time, make it repeat often.

The next step is a daemon for the Rust implementation. It would own the ledger. Hooks and more than one agent would reach one running process, instead of each run starting a process and reading the ledger again.

This would make the framework much more useful for agents that call it all the time. It would be opt-in: without the daemon, the programs would run as they do now.

[Issue 11](https://github.com/ynishi/agentapp/issues/11) tracks the work.

### A decision on the Rust prototype

The Rust implementation is a prototype that you vendor. The project has yet to decide whether to promote it. Until then, the crate stays unpublished.

## What stays true

agentapp is a prototype. Read the [known limitations](../limitations) before you rely on it.
