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

## Next step

Follow the [quickstart](../quickstart) to run the sample app.
