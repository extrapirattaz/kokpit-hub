# Kokpit Hub

A self-hosted control room for AI coding agents, with what **Kokpit / Auto IA** brings on top: several people with
their own limits, local models on their phones, a model adviser, desktop and phone apps, and a choice of memory. It is
built on the server of [Harness Maxxing](https://github.com/makushingu/harness-maxxing).

Kokpit Hub is a **modified fork** of Harness Maxxing by FEU and RomainPlus. It is not affiliated with them. It does not
replace Claude Code or any other agent: it runs them.

## Status

Early work, **not a release**. Installed once on a real Ubuntu server in user mode (no root); the rest was tried on a
test server.

| Feature | State |
|---|---|
| Everything upstream Harness Maxxing does | included |
| Members with their own paired devices | done |
| Dashboard: features, models, daily token limit, pause, revoke | done |
| Member page: Chat, Work, Code, Advisers, on local models, without tools | done |
| Model adviser with mandatory independent review (skill `kokpit-advisor`) | done, plan as text and Mermaid; no graph editor |
| Choice of memory: `memory.md` files, a KNO vault, or none | done, command line only |
| Machines: this server, computers paired with Harness Link, added model servers, GPUs, synchronisations | done, in `/kokpit/admin` |
| Apps: Windows, Android (member page or owner's control room), Linux launcher | done, build them yourself |
| Visual workflow graph, image creation, remote desktop from Cockpit | not ported |

## Members and devices

Sign in as the owner, open `/kokpit/admin`, add a person and give them a pairing code; they use `/kokpit/` or an app.
They only talk to the local models you allow. Details and security model: [docs/kokpit/MEMBERS.md](../docs/kokpit/MEMBERS.md).
Apps and how to build them: [apps/README.md](../apps/README.md).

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

Run as a normal user, the installer changes nothing of the system (no packages, firewall or SSH): this fork was
installed that way on Ubuntu 26.04. Read the upstream [security page](../docs/user/15-security.md) first: a root
installation changes the firewall and SSH settings.

A user-mode server listens on 127.0.0.1 only. To reach it from other devices of your network, put an HTTPS reverse
proxy in front that adds `X-Forwarded-For` (Caddy does): a proxy that does not (socat, a plain TCP relay) makes
every client look local to the server.

## Known limits

- The interface and the command (`maxxing`) still carry the upstream name. Renaming is pending, and the upstream
  license does not allow using its name or logo for a fork: do not present this as a product in the current state.
- The KNO connection is covered by tests with a stand-in agent, not yet tried with a real KNO vault and a real agent.
- Restrictions apply to members. Anyone who knows the owner password, or uses the upstream sign-in, still has full
  control of the server.
- Members have no agent sessions: their Work and Code modes are conversations with a local model, without tools.
- The apps were tried on an Android 15 emulator and on Windows 11, not on a physical phone or a Linux desktop. The
  Android app trusts the certificate authorities installed by the person on the phone (a home server's own CA).
- The dashboard is not linked from the control room's menu: open `/kokpit/admin`.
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
