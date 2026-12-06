---
title: Requirements
weight: 1
---

This page lists what you need to run agentapp and says how it starts.

## What you need

- Python 3.11 or newer.
- A checkout of the [agentapp repository](https://github.com/ynishi/agentapp).

agentapp uses the Python standard library only. agentapp is not a pip package and has no install step. You download nothing beyond the checkout.

## How an app starts

Each app has an entry script, such as `python/plan/manage.py`. The script puts `python/` on `sys.path` itself, so you run it with the interpreter's isolated mode:

```sh
python3 -I python/plan/manage.py --help
```

The `-I` flag leaves the current directory off `sys.path`. Run the app from the project root: the app keeps its state in `.agentapp/` under the current directory.

## Choose who acts

The environment variable `AGENTAPP_ACTOR` says who runs the command. Its value is `ai:<name>` or `human:<name>`. When you leave it unset, the actor is an AI. The framework does not check the claim.

## What the Rust implementation needs

The repository also has a Rust implementation, a prototype. To use it you need:

- A Rust toolchain that supports edition 2024, with `cargo`.
- A checkout of the repository.

`cargo` downloads the crates the Rust implementation depends on. An app is a program that you build, such as `rust/target/release/plan`, not an entry script. You run it from the project root, as you do a Python app, and it keeps its state in the directory `.agentapp` under the current directory. `AGENTAPP_ACTOR` works the same way. See [the Rust implementation](../../rust) to build and run it.

## Next step

Follow the [quickstart](../quickstart) to run the sample app.
