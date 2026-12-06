---
title: The ledger
weight: 5
---

This page describes the ledger, the file that holds every run, and how to check that nobody changed it.

## What the ledger is

The ledger is a JSON Lines file: one record per line, never edited. An app keeps it at `.agentapp/<app>/ledger.jsonl` under the project root. `init` creates it.

Every run adds one record, whatever its status. This covers refused and failed runs. A run that only asks for help or the version adds none. A run that finds a broken ledger adds none either.

The ledger also records the version of the app. When the version differs from the one in the last record, the run adds an `app-changed` record before its own. The version is a SHA-256 hash of the framework's and the app's `.py` files.

## State comes from the ledger

The state of a subject is never stored. The framework folds the ledger every time: it reads the records that applied a transition, in order, and a subject's state is where its last step ended. `status` and `self.ai.subjects` read the same fold.

## The hash chain

Each record holds its sequence number, the hash of the previous record, and its own hash. The first record points to a previous hash of 64 zeros. A record's hash is SHA-256 over its content as compact JSON with sorted keys.

A run reads the ledger, runs the command and appends the record under an exclusive file lock. Two runs at once wait for each other. The framework writes each record with one write call and then syncs it to disk.

## Check the chain

```sh
$plan audit verify
```

On a sound ledger, `verify` prints how many records the chain holds. On a broken one, it names the first record that does not hold, exits with status 1, and appends nothing.

`verify` is the one command that runs on a broken ledger. Every other run on a broken ledger is `unusable` and runs nothing. A missing ledger is also `unusable`, and the `fix` in the envelope says to run `init`. No other command starts a new chain by itself, because a new chain would hide the loss of the history.

## Read the history

`audit` has three actions:

- `audit log` prints the records. Narrow it with `--subject <id>` or `--tail <n>`.
- `audit why <subject>` prints each step the subject took: who took it, when, and from which state to which.
- `audit verify` checks the chain.

## What the chain does not do

The chain detects a change. It does not prevent one. Anyone who can write the ledger file can rebuild the whole chain. See [known limitations](../limitations).
