# Kokpit Hub

A self-hosted control room for AI coding agents, on its way to merge **Kokpit / Auto IA** (local models, several
users, device restrictions, desktop and phone apps) into the server of
[Harness Maxxing](https://github.com/makushingu/harness-maxxing).

Kokpit Hub is a **modified fork** of Harness Maxxing by FEU and RomainPlus. It is not affiliated with them. It does not
replace Claude Code or any other agent: it runs them.

## Status

Early work, **not a release**. One Kokpit feature is in; the others are planned.

| Feature | State |
|---|---|
| Everything upstream Harness Maxxing does | included |
| Choice of memory: `memory.md` files, a KNO vault, or none | **done**, command line only |
| Several users, each with their own access | planned |
| Device dashboard: token limits, blocked models, blocked features | planned |
| Local models as session models (Ollama) | planned |
| Model adviser and workflow graph with mandatory review | planned |
| Windows app, Android app | planned |

The plan and its order are in [docs/kokpit/ROADMAP.md](../docs/kokpit/ROADMAP.md).

## Memory choice

```bash
maxxing kokpit memory                               # show the current provider
maxxing kokpit memory kno --vault /path/to/vault    # use a KNO vault through MCP
maxxing kokpit memory off                           # keep no memory
maxxing kokpit memory files                         # back to memory.md files
```

Your `memory.md` files are never edited or deleted. Details: [docs/kokpit/MEMORY.md](../docs/kokpit/MEMORY.md).

## Install and use

Requirements and installation are those of the upstream project: see its [README](../README.md). To install this
fork, clone it and run the installer from your copy:

```bash
git clone -b kokpit https://github.com/extrapirattaz/kokpit-hub.git
bash kokpit-hub/install.sh
```

An installation made this way never updates itself from upstream: to update, `git pull` in your clone and run the
installer again.

This fork has **not been installed on a real server yet**. Read the upstream
[security page](../docs/user/15-security.md) first: a root installation changes the firewall and SSH settings.

## Known limits

- The interface and the command (`maxxing`) still carry the upstream name. Renaming is pending, and the upstream
  license does not allow using its name or logo for a fork: do not present this as a product in the current state.
- The KNO connection is covered by tests with a stand-in agent, not yet tried with a real KNO vault and a real agent.
- Until restrictions exist, everyone who signs in has full control of the server.
- The upstream anonymous install counter is unchanged: the installer asks, and `ANON_COUNT=0` refuses it.

## Staying close to upstream

`main`, `beta` and `stable` mirror upstream and are never edited. Kokpit work lives on `kokpit`. A daily workflow
merges new upstream versions into a `sync/...` branch and runs the tests:
[docs/kokpit/UPSTREAM.md](../docs/kokpit/UPSTREAM.md).

## License

[Harness Maxxing Fair Source License 1.0](../LICENSE), unchanged, Copyright (c) 2026 FEU and RomainPlus. It is not an
open source license: free to use and modify, **no selling, no paid hosting or paid offer** without the written consent
of its owners. This fork's changes are distributed under the same terms.

## Collaborators

- **[extrapirattaz](https://github.com/extrapirattaz)** - main author of Kokpit Hub.
- **Claude** (Anthropic's AI model) - co-author, in collaboration with extrapirattaz.

Upstream authors: FEU and RomainPlus, and the Harness Maxxing contributors.
