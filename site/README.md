# The agentapp site

The source of the project site: Hugo, with the Hextra theme as a Hugo module. The pages are in `content/`. The rules for writing them are in [WRITING.md](WRITING.md).

## Tools

- Hugo (extended): the version is in [.hugo-version](.hugo-version).
- Vale: the version is in [.vale-version](.vale-version).
- Go: the version is in [go.mod](go.mod). Hugo needs it to fetch the theme.
- [just](https://github.com/casey/just).

A `just site-*` recipe stops when the Hugo or Vale on your path differs from the version in those files.

## Commands

Run these from the root of the repository.

| Command | What it does |
|---|---|
| `just site-serve` | Serves the site on this machine, with live reload. |
| `just site-build` | Builds the site into `site/public`. |
| `just site-lint` | Runs `vale sync`, then Vale on `site/content/` and on `WRITING.md`. |
| `just site-check` | Runs `site-build` and `site-lint`. The `site` job of the `check` workflow runs it. |

`just site-build <base_url>` builds for another address. The deploy uses this.

## Publishing

A merge to `main` that changes `site/` publishes the site. The workflow `pages.yml` runs on each push to `main` that touches `site/`, and only on `main`. The repository is public, so what the site shows is public once it is pushed. The checks before the merge (the `site` job, and the scans on each commit) are the gate.

The repository owner sets this up once:

1. In the repository settings, turn on GitHub Pages and choose GitHub Actions as the source.
2. In the `github-pages` environment, limit deployment branches to `main`. Add no required reviewers, or each merge waits for an approval.
3. To make the `site` job a required check, add it to the ruleset of `main`.

To publish without a change to `site/`, run the `pages` workflow from the Actions tab.
