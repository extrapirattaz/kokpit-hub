# Kokpit Hub

**One app for your AI work, on your own machines, with your own models.**

Talk to your local models, hand them projects with the real coding tools - Claude Code, Codex, OpenCode, GitHub Copilot CLI,
Qwen Code, Pi, DeepSeek Harness, Mistral Vibe - and make agents that work alone. From a browser, a Windows program or an
Android phone. No account, no key, no counter: your conversations and your files stay at home.

![The harness, the engine, the model and the permissions of a conversation](docs/assets/readme/work.webp)

## Working with the 1.2 preview

Open **Chat** to start a conversation. Keep **Sandbox** on for temporary work. Download files before the expiry shown in Chat or before deleting the conversation. To work in a project, leave the sandbox and choose whether to copy the files. A model without tools can answer directly but cannot edit files.

Old conversation links still work. **Continue** puts selected excerpts in a new draft for review. The original conversation remains available. Find **Machines**, **Files** and **Git** on Home, and **Mixte** on Agents. Debug is available to the owner.

## Install

**1. The server**: the computer with your graphics card, or any machine that is always on. In a terminal, on Linux (Ubuntu,
Debian, Fedora, Arch) or macOS:

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/extrapirattaz/kokpit-hub/kokpit/install.sh | bash
```

On Windows 10 or 11 (through WSL 2), in PowerShell:

```powershell
irm https://raw.githubusercontent.com/extrapirattaz/kokpit-hub/kokpit/install.ps1 | iex
```

**2. Open the link it prints.** You make your administrator account, then a few screens do the rest: your machines, the models
and engines you already have (or one to install), the harnesses to download.

**3. Your other devices**, from the [latest release](https://github.com/extrapirattaz/kokpit-hub/releases/latest):

| File | For |
|---|---|
| `Kokpit-Hub-1.1.0-complet.exe` | Windows 10 and 11, the whole app; lets the harnesses work on this PC |
| `Kokpit-Hub-1.1.0-complet.apk` | Android 11 and later, the whole app |
| `Kokpit-Hub-1.1.0-membre.exe`, `-membre.apk` | the people you add to your Hub |
| `Kokpit-Hub-1.1.0-linux.sh` | Linux |
| `SHA256SUMS.txt` | checksums |

iPhone and iPad: open the server's address in Safari, then Share → **Add to Home Screen**. The programs are not signed: Windows
may warn (**More info → Run anyway**).

**What you need**: a machine with 4 GB of memory for the Hub. The first start proposes a model that fits yours: a graphics card with
4 GB is enough to begin, 11 GB or more to work comfortably; without one, a small model answers, slowly. Details: [Installation](docs/user/02-installation.md).

## What it does

- **The official harnesses, untouched.** Kokpit Hub starts the publisher's own program and sits on top. Pick the harness, then the
  inference engine (Ollama, SGLang, vLLM, llama.cpp, LM Studio...), then the model, in each conversation.
- **Their own permissions.** The modes of each harness under its own names, automatic by default. Claude Code's automatic check,
  which normally asks Anthropic, is done by your model, at home.
- **New versions without surprise.** A new version of a harness is tried on the side with a whole job; it replaces the old one
  only if it works.
- **On the server or on your PC.** The same harness can run on your Windows computer, in its folders, with the model on the server.
  A project can keep the same folder on both.
- **The terminal, one click away.** The harness's own interface, with the model, the permissions and the folder you chose.
- **A terminal beside the chat.** On the server or on your Windows PC, one click, whichever the harness runs on.
- **Three modes.** Normal shows everything, Project shows one project only, Infinite is an encrypted chat that leaves nothing
  ([how, and its limits](docs/kokpit/INFINITE.md)).
- **Agents.** Lasting roles with a mission, a schedule and a memory. They write to you when they have something to say.
- **"Download Ponytail", "use Serena".** Ask any harness for a plugin, a skill or an MCP server: it finds it, installs it and says
  what it adds. It then works in every harness.
- **Model stats.** For the curious: tokens per second, time to the first token, memory and graphics cards, live.
- **Your setup, in one button.** Import the skills, connections and plugins of Claude Code, the Claude app and Codex. Connect
  [KNO](https://github.com/extrapirattaz/kno) and every harness shares the same memory.
- **Several people.** Each with an account, the models, the tools and the hours you allow.
- **The rest of the house.** Machines, local models (text, images, voice, video), files, Git and pull requests, connectors.

![Harnesses: installed, checked, updated](docs/assets/readme/harnesses.webp)

In English, French, German, Spanish, Italian, Portuguese, Japanese and Chinese.

## Is it safe?

- The server answers on your home network, through Tailscale, or on your domain with HTTPS: you choose at installation.
- A harness works with the rights of the account the Hub runs under. In automatic mode it decides alone for safe actions; choose a
  mode that asks, or read only, for work that must not go wrong. What each mode really does: [Harnesses](docs/user/40-engines.md).
- Nothing is sent to the authors of Kokpit Hub, nor to those of Harness Maxxing. The Internet is used for updates, for downloads
  and for what you ask an agent to look up: [the list](docs/user/23-license.md).

Found a hole? [SECURITY.md](SECURITY.md).

## Documentation

It is in the app (the book, at the bottom of the menu) and in [docs/user](docs/user): [First start](docs/user/03-onboarding.md) ·
[Harnesses](docs/user/40-engines.md) · [Your Windows computer](docs/user/41-windows.md) · [Local models](docs/user/52-local-models.md)
· [Agents](docs/user/30-agents.md) · [Command line](docs/user/17-cli-reference.md).

Update: `kokpit update` on the server, or Settings → Updates. Remove: `kokpit uninstall`.

To build or change it: [CONTRIBUTING.md](CONTRIBUTING.md), [CLAUDE.md](CLAUDE.md) (the rules of the code), [apps](apps/README.md).

## License

[AGPL-3.0-only](LICENSE). Kokpit Hub is a **modified version of [Harness Maxxing](https://github.com/makushingu/harness-maxxing)
2.3.0**, © 2026 Harness Maxxing - FEU and RomainPlus, merged with Kokpit and Auto IA. It is not an official release of Harness Maxxing
and its authors do not support it: see [NOTICE.md](NOTICE.md). The harnesses keep their own licenses and names, which belong to
their publishers.
