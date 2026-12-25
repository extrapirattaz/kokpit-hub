# Staying up to date with upstream

| Branch | Content |
|---|---|
| `main`, `beta`, `stable` | mirrors of [upstream](https://github.com/makushingu/harness-maxxing), fast-forward only |
| `kokpit` | upstream `stable` plus Kokpit's changes (default branch) |
| `sync/<upstream version>` | `kokpit` with a newer upstream `stable` merged in, waiting for review |

`.github/workflows/upstream-sync.yml` runs every day and on demand: it updates the mirrors and, when upstream `stable`
has commits that `kokpit` lacks, merges them into `sync/<version>` and runs the server tests (after a merge: `python scripts/product_name.py --fix`). It never changes
`kokpit` by itself. A merge conflict fails the run.

`CHANGELOG.md` is Kokpit Hub's own: upstream's entries go to `docs/dev/CHANGELOG-harness-maxxing.md` when a merge brings some,
and `BASE_VERSION` (`server/maxxing/__init__.py`) follows, with the version named in `README.md` and `NOTICE.md`.

To accept a sync:

```bash
git fetch origin
git switch kokpit
git merge --no-ff origin/sync/<version>
git push
```

By hand, without the workflow:

```bash
git remote add upstream https://github.com/makushingu/harness-maxxing.git
git fetch upstream
git switch kokpit
git merge upstream/stable
```

Sending a change back to upstream: follow their `CONTRIBUTING.md`, which requires a contributor license agreement and
commits that credit people only.
