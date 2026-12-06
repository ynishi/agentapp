---
title: Known limitations
weight: 7
---

This page lists what the prototype does not guarantee. Read it before you rely on agentapp. The full text, with the exact cases, is in [CONTRIBUTING.md](https://github.com/ynishi/agentapp/blob/main/CONTRIBUTING.md#known-limitations-of-the-prototype).

## The actor is self-declared

Whoever runs a command says whether the actor is an AI or a person. Nothing authenticates the caller. A caller that claims to be a person can take a step reserved for a person. Stopping that is the job of whatever hosts the agent.

The same holds for the `approver` of the Rust implementation. A caller can claim to be `ai:reviewer`, and an agent that proposed a step can approve it under another name. `OtherThan` checks that the two claims differ, not who ran the command.

## The emitted hook is not a trust boundary

The hook that `emit hook` writes works only inside Claude Code. It reads the text of a Bash command, so a caller that means to get around it can. The list of cases it misses is in CONTRIBUTING.md.

## A context hook trusts the word of its command

A hook written with `--event SessionStart` or `--event UserPromptSubmit` runs one command of the app. The command says it only reads, with `@for_ai(reads=True)`. That is a promise by its author. The framework does not check that the command writes nothing but the ledger line every run leaves. The text goes to the agent's context unchanged.

## The app hashes its own version

The ledger records a hash of the app's source so that a change of version shows. The app computes that hash itself, so a rewritten app could report a false one.

## The hash chain detects, it does not prevent

A reader can tell when someone changes or removes a record. Anyone who can write the ledger file can rebuild the whole chain.

## Report a security problem

These limitations are out of scope for security reports. For other reports, read the [security policy](https://github.com/ynishi/agentapp/blob/main/SECURITY.md).
