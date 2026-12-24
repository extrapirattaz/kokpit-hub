# Kokpit Hub

One self-hosted app for your AI work, on your own server, with local models first. A modified fork of
[Harness Maxxing](https://github.com/makushingu/harness-maxxing) (2.3.0), merged with Kokpit and Auto IA.

## Download

**[Latest release](https://github.com/extrapirattaz/kokpit-hub/releases/latest)** - version 0.19.0

| File | For |
|---|---|
| `Kokpit-Hub-0.19.0-complet.apk` | Android 11+, the whole app (owner and administrators) |
| `Kokpit-Hub-0.19.0-membre.apk` | Android 11+, the member app (sign in with the account an administrator made) |
| `Kokpit-Hub-0.19.0-complet.exe` | Windows 10/11, owner and administrators |
| `Kokpit-Hub-0.19.0-membre.exe` | Windows 10/11, member |
| `Kokpit-Hub-0.15.1-linux.sh` | Linux |
| `SHA256SUMS.txt` | Checksums |

iPhone and iPad: open the server's address in Safari, then Share -> **Add to Home Screen**.

Each app is a window on **your** server: it asks for its address once, then you sign in with an account of that
server. No third party. The Windows
programs are not signed, so Windows may warn. Details: [apps/README.md](apps/README.md).

## Install the server

Kokpit Hub runs on your own machine: nothing goes to a cloud, accounts and passwords stay in its own database.
One command, then open the link it prints and create the administrator account.

On Linux the front of the server is a small Rust program ([core/](core/src)): it holds the port, serves the page and the
live updates, carries the synced folders and the conversations with a local model (their queue, their stream, what is saved), refuses unknown visitors and starts the Python part again if it falls, with the
page still open. The same program follows each agent while it works or waits (2 MB per conversation), and runs the Infinite
mode, one closed process per conversation.

On Linux (Ubuntu, Debian, Fedora, Arch) or macOS, in a terminal (as root for a server, or as a normal user):

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/extrapirattaz/kokpit-hub/kokpit/install.sh | bash
```

On Windows 10/11 (it uses WSL 2), in PowerShell:

```powershell
irm https://raw.githubusercontent.com/extrapirattaz/kokpit-hub/kokpit/install.ps1 | iex
```

Then install the app of each computer or phone from the table above and give it the server's address. Updates:
`kokpit update` on the server (or Settings -> Updates). The installer asks how the app is reached: **local** (your
home network only) or **Tailscale** (your own devices only) keep it out of the Internet's reach; **domain** puts it on
the Internet behind HTTPS.

## What it does

- One menu: Home, Chat, Work, Mixte, Agents, Advisers, People, Machines, Local models, Connectors, Files, Git.
- Three modes at the top: **Normal** shows everything, **Project** one project and nothing of the others (chats, Work,
  agents, search, counters), **Infinite** an encrypted chat that leaves nothing, with or without a sandboxed computer,
  unless you save it behind a passphrase ([how, and its limits](docs/kokpit/INFINITE.md)).
- **100 % local**: no Claude, ChatGPT nor cloud key can be connected, and a sign-in left on the server is never used.
- **Advisers** have a face and answer in every project; the first one is the guide of the app. One click makes any of
  them an agent, in the sub-folder "Advisers". Agents are listed by project, then by sub-folder.
- Chat is a plain chat with a local model. **Tools & Internet**, under the message box, turns it into an ephemeral
  chat: the model searches the web, runs commands and makes files in a sandbox (every right inside, read only
  everywhere else); a new chat, another page or closing the app deletes the sandbox and the conversation, not even
  kept in the trash. Nothing stays on the computer.
- **Connectors**, in the menu: a catalogue of MCP connectors added in one click (Notion, Linear, GitHub, Slack,
  Figma, Stripe, Playwright, databases...; a service with its own sign-in opens its page, a key goes to the server's
  vault), and **one Google account** for Gmail, Drive, Calendar, Docs, Sheets, Slides, Forms, Tasks, Contacts and Chat:
  its OAuth client pasted once, one sign-in, then a switch per service. **Plugins**: Claude Code's own marketplaces
  (the official catalogue, Anthropic's skills, Ponytail, any GitHub repository): what a plugin adds and every command it
  runs by itself are shown before installing, its commands join the "/" menu, and what it says appears in the session.
  **MCP registry**: the official one, searched from the page, with the exact command shown first. **Messaging**:
  Telegram and Discord with one key, WhatsApp with Meta's key or the phone's QR code. The guide can find and prepare all
  of these; only you press the button.
  **Skills**: every skill the harnesses see, those of the plugins included. In the Windows app a sign-in opens in the
  browser and its return is caught by the app: nothing to paste.
- **Import from Claude Code**: the MCP servers, skills, marketplaces and plugins of Claude Code (CLI or desktop) on
  the server (Ubuntu) or, in the Windows app, on the PC; tick all of them, only the skills, or one by one.
- Local models -> each kind (text, vision, images, video, voice, dictation) has **Talk to it**: click a model and talk
  to it at once. Image and video models of ComfyUI (SDXL, Qwen Image, Wan, LTX) work from a prompt too. The talk is
  ephemeral and Download keeps what was made; in Project mode every image, video and sound is also saved in the
  project's folder `Créations`.
- **100 % local**: every turn of Work, the agents, titles and summaries runs on a model of your network (Ollama);
  a cloud model is never called, no Anthropic, OpenAI or other account is asked, dictation and voice are local.
- **Harness, engine, model**: pick the harness (Claude Code, Codex, OpenCode, GitHub Copilot CLI, Qwen Code, Pi,
  DeepSeek Harness, Mistral Vibe),
  then the inference engine (Ollama, the Delta router, llama.cpp, SGLang, vLLM, DwarfStar), then the model. A model
  of the Delta router is offered only to the harnesses whose protocol it passed in a real tool-call test, with the
  context the server really runs; a harness without a model of its own takes the server's local default model.
- Advisers has its own menu: create, change and delete advisers, tick who may talk to each one (everyone, nobody or
  person by person), and talk to them.
- Accounts: the first start creates the administrator account (a name, an e-mail kept on your server only, nothing is
  ever sent to it, and a password). People adds other accounts with a name and a password: **administrators** (several
  are allowed) sign in to the whole app with their name; **users** get the member page, with what an administrator
  allows them (Chat, Work, Code, Advisers, **Work with tools** - always in a sandbox deleted with the conversation -,
  models, transcription models, advisers one by one, hours, minutes, tokens).
- First start: after the account, choose the folder shared by every computer (the PC's own folder too, in the Windows
  app) and connect KNO, so the models write their notes there, signed with the model, the conversation, the mode and
  the goal.
- Work happens **on the computer** itself, in its project: no sandbox, for Work or for agents (the Chat's ephemeral
  Tools & Internet and a person's Work with tools keep their own sandbox). **Allow everything** lifts every
  limit until you turn it off: no permission asked, no wall around the project, and root commands (which a one-time
  `sudo` line, shown by the app, makes possible). Off, the model judges its commands itself and `sudo` is refused.
- Automatic agent (Settings -> General): the model may schedule its own checks and write to you later, when it finds an
  error or something worth knowing.
- Machines shows every machine with its role, what it is for, its processor, memory, disks, graphics cards and how long
  it has been on, this computer included (Windows app); a click on the pencil changes its name, role and purpose.
- Local models finds every model on the server: Ollama and other servers, but also the image, video and 3D models of
  ComfyUI, the Hugging Face cache and the voice models (Whisper, Piper, Coqui) found on the disk.
- Agents you make in one click: Home -> **Create an agent**, pick its brain (a local model), where it lives and what it
  may reach (the Internet, the browser, asking before acting, each paired device); it works on the computer, never in a sandbox. It starts with no goal:
  give it its mission ("every day at 1 pm, check my machines and send me a security report") and it writes its own
  role, its schedule and its skills, then improves a skill each time a detail changes. Home shows each agent, whether
  it is working, its next run and its skills; make as many as you want. Its memory is KNO, as for every conversation.
  Under its message box, an on/off **Allow everything** switch lets it act without limit (root commands too) until
  you turn it off; a run started by outside text (webhook, e-mail) never gets it, and the agent cannot turn it on itself.
- Home lists your machines: the AI server (graphics cards, models, harnesses), the NAS, a data center machine or a VPS
  (Hostinger or any other), and the computer you use (its harnesses, in the Windows app). Machines -> **Add a
  machine** takes an address, a name and a role; the pencil of a card renames it, changes its role or takes it off the
  list (`kokpit kokpit machine HOST --label NAME --role vps` does the same).
  With models on several machines, Chat shows where each one runs.
- In the Windows app, Machines -> Agent on this computer: Claude Code or Codex, installed on the PC, works in a folder
  you pick there, on a model of the server (its Ollama). Nothing goes to Anthropic or OpenAI; Stop ends the whole run.
  **Allow everything** runs it without permission or sandbox; **Restart as administrator** gives it the rights of an
  administrator of the PC (Windows asks you first), **Back to normal user** takes them away.
- **Overview** gathers the connection, the machines, the services of the server (state, restart, log), the shared folders
  and the administration of the server, in Normal and in Project mode, on a phone too.
- **Project mode** shows one project: Chat, Work, Agents, Helpers, Local models, Files (its folder only), Overview,
  Machines, SSH and sync, and Connectors (connectors and skills are shared by all, and go to every harness that accepts
  them). Its agents are told to work in its folder only. **New project** finds or creates its KNO project.
- **SSH and sync**, in the Windows app: Connect / Disconnect, an SSH terminal, and the services of the server on
  addresses only this PC can use. It connects when the app opens if you ask it to, with your own SSH key: no password.
  A folder you pick can be shown to the server while you are connected: it is a live view, not a copy.
- **In a terminal**: `kokpit` on the server opens a menu, like `ollama`: a coding tool (Claude Code, Codex, OpenCode,
  Copilot, Qwen Code, Pi, DeepSeek Harness, Vibe, Hermes), then a model of the server, and the tool opens on it with the
  context you chose in the Hub. `kokpit watch` follows an agent live. In Work, the terminal button under a conversation
  opens the tool's own interface on the same model (the terminal is off until you turn it on with your password).
- **Context of each model**: a click on the gauge of a conversation says how far it goes before it is summarized: the
  model's maximum, a number of tokens, or **Automatic**, which keeps a fifth of the model's window free and never passes
  the general limit of Settings -> Engine. Every harness is told, so it also works in the middle of a long turn.
- Local models in VS Code: pick a model and its context on the same page, or ask the guide ("I want this model in VS Code
  with its largest context"). Kokpit writes in a group of its own and leaves your other VS Code models alone.
- In the Windows app, SSH and sync -> Folders kept in sync: a folder of the PC and its copy on the server stay the same both
  ways, in the background while the app is open. A server project can work in the copy (one button creates it);
  what it changes comes back to the PC. Nothing is deleted: a removed file goes to `.kokpit-corbeille`.
- Git: the repositories of the server and of your GitHub account drawn as graphs (branches, commits), and their pull
  requests: conversation, files with their diff and line comments, checks with their logs, approve, ask for changes,
  merge or close. Add a GitHub token in Settings -> Keys; the Git page lists the rights it needs (read-only to see,
  read and write to comment, approve and merge). The token stays on your server.
- Agents write to you: when an agent answers or a notification arrives, a banner in the app, or a system notification
  when it is not in front (Windows app: in the notification area; Android app: checked about every 15 minutes, even
  closed; a click opens the page). Silent agents never ring; Settings -> Alerts turns it off. No push service: only
  your server is asked.
- Android app: files asked for in a page go to the phone's Downloads, an outside link opens in the browser (as in the
  Windows app), and the page comes back by itself when Android takes its memory.
- Local models first (Ollama, no account needed); nothing is sent to the Harness Maxxing servers.
- On the server the command is `kokpit` (`kokpit password`, `kokpit update`).
- Projects and their conversations, linked to a KNO memory vault in one click,
  with a search; a project page offers to clarify it, try an idea or read its sources.
- Each Work conversation picks its harness: Claude Code, Codex or OpenCode (on local models). Chat answers with the
  local model alone, or, with Tools & Internet, in a sandbox with the Work harness.
- Mixte: a planner agent turns a task in words into a plan, each step on the installed model that suits it best.
- The Windows program has the app's icon (the same as on the phone).
- Dictation with a local Whisper, its language and model next to the microphone.
- Member page for people you add (`/kokpit/`, any browser): English, French or Czech, a dictation language by the
  microphone and three text sizes.

Project notes: [docs/kokpit](docs/kokpit/ROADMAP.md). Guides, tours, starter packs, newsletters and extension
widgets of the original were removed. Everything below this line is the original Harness Maxxing page.

---

<p align="center">
  <a href="https://harness-maxxing.com"><img src="docs/assets/readme/banner.webp" alt="Harness Maxxing - the control room for your AI agents" width="100%"></a>
</p>

<p align="center">
  <a href="https://harness-maxxing.com"><b>Website</b></a> ·
  <a href="https://harness-maxxing.com/demo/"><b>Live demo</b></a> ·
  <a href="https://harness-maxxing.com/docs/"><b>Docs</b></a> ·
  <a href="https://discord.com/invite/jnSDSdvyQ2"><b>Discord</b></a> ·
  <a href="https://x.com/HarnessMaxxing"><b>X</b></a> ·
  <a href="CHANGELOG.md"><b>Changelog</b></a>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--only-blue" alt="License: AGPL-3.0-only"></a>
  <a href="https://github.com/makushingu/harness-maxxing/releases"><img src="https://img.shields.io/github/v/release/makushingu/harness-maxxing?include_prereleases&label=version&color=2563eb" alt="Latest version"></a>
  <a href="https://github.com/makushingu/harness-maxxing/commits/beta"><img src="https://img.shields.io/github/commit-activity/m/makushingu/harness-maxxing/beta?label=commit%20activity&color=2563eb" alt="Commit activity"></a>
  <a href="https://github.com/makushingu/harness-maxxing/commits/stable"><img src="https://img.shields.io/github/last-commit/makushingu/harness-maxxing/stable?label=last%20commit&color=2563eb" alt="Last commit"></a>
  <a href="#install"><img src="https://img.shields.io/endpoint?url=https%3A%2F%2Fapi.harness-maxxing.com%2Fv1%2Fbadge%2Finstalls" alt="Installs"></a>
  <a href="https://discord.com/invite/jnSDSdvyQ2"><img src="https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
  <a href="https://github.com/makushingu/harness-maxxing/stargazers"><img src="https://img.shields.io/github/stars/makushingu/harness-maxxing?style=social" alt="GitHub stars"></a>
  <a href="https://x.com/HarnessMaxxing"><img src="https://img.shields.io/badge/X-@HarnessMaxxing-black?logo=x" alt="X (Twitter)"></a>
</p>

# Harness Maxxing

**A self-hosted control room for your AI agents** (Claude Code, Codex, OpenCode, Maxxing Code...). Many persistent
conversations organised by project and topic, plus memory, agents, files, tasks, scheduled jobs, a Telegram bridge and a memory backup -
installed on your own server with one command and configured from a guided web onboarding.

Free and [open source](#open-source) (GNU AGPL v3). No key, no account:

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://get.harness-maxxing.com | bash
```

Run it on an Ubuntu, Debian, Fedora or Arch server (as root, or as a normal user), on a Mac, or on Windows (WSL 2); details in [Install](#install) below. Want to look around first?
Open the [live demo](https://harness-maxxing.com/demo/) in your browser (fake data, nothing to install).

## Why Harness Maxxing

- **Claude Code, always on.** Sessions live on your server, not in a terminal tab: close the laptop, continue from
  your phone or Telegram, and find everything where you left it.
- **It remembers.** Each project and topic has its own `CLAUDE.md` and `memory.md`, loaded automatically and kept
  short by shipped skills.
- **It works while you are away.** Scheduled jobs, agents with their own role and daily budget, webhooks and a
  notifications feed.
- **Your server, your account.** It runs the official Claude Code CLI with your own Claude subscription or API key;
  your conversations and credentials stay on your server.

## Screenshots

<table>
  <tr>
    <td colspan="2"><img src="docs/assets/readme/sessions.webp" alt="Sessions: several Claude conversations side by side"><br><sub><b>Sessions</b> - projects and topics on the left, conversations side by side, tool calls as cards.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/readme/dashboard.webp" alt="Dashboard"><br><sub><b>Dashboard</b> - activity, cost, crons, tasks and your own widgets.</sub></td>
    <td width="50%"><img src="docs/assets/readme/agents.webp" alt="Agents"><br><sub><b>Agents</b> - lasting roles with their own memory, triggers and budget.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/readme/tasks.webp" alt="Tasks"><br><sub><b>Tasks</b> - kanban, list and calendar on a plain <code>tasks.json</code>.</sub></td>
    <td width="50%"><img src="docs/assets/readme/infra.webp" alt="Infra"><br><sub><b>Infra</b> - every site, database, bucket, domain and server in one place.</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/assets/readme/mobile.webp" alt="Harness Maxxing on a phone" width="280"><br><sub>The same sessions on your phone: here a plan waiting for your OK.</sub></p>

_Screenshots from the [live demo](https://harness-maxxing.com/demo/) (fake data)._

## Features

- **Sessions** - project -> topic -> any number of persistent sessions. Columns side by side, live
  streaming, tool calls as cards, diffs, attachments (drag & drop, paste), message queue (steer, edit,
  side questions that do not interrupt), plan mode, stop, model per session (showing the model
  that really answered), cost and context gauge (a click sets, model by model, how many tokens before the conversation is
  summarized, up to all the model can take), compact and hand-off, archive, move to another topic,
  full-text search, command palette, keyboard shortcuts. Sessions list in three layouts with favorites,
  recent sessions and an emoji per project.
- **Memory that organises itself** - `CLAUDE.md` + `memory.md` at workspace, project and topic
  level, loaded automatically; shipped skills keep it up to date and compact.
- **Files** - browse, edit with conflict detection, upload, trash; one viewer for every file and folder
  (pictures, video with a quality choice, audio, PDF, markdown, CSV tables, HTML pages in a sandbox, archives, fonts, code) with
  ← / → through a conversation's or a folder's files.
- **Starter projects** - ready-made projects for your kind of work (online store, affiliate site, content
  creator, apps, second brain, freelance): topics that already know the job and ask you a few questions.
- **Notifications feed** - one place for what happens: cron runs, Stripe sales, Shopify orders, GitHub runs,
  any webhook or script (`maxxing feed post`); dashboard panel, optional Telegram thread posted by the bot,
  per-source rules, "Ask Harness" about an event.
- **Code in a session** - when Claude changes a git repository, a button under its answer opens the diff (this turn,
  the whole session, not committed, the whole branch); undo a file, revert to before a message, commit with a
  proposed message, push, open a pull request with its checks; a terminal under the conversation (optional code mode).
- **Infra** (optional) - every site, database, bucket, domain and server: this server, your other servers (SSH,
  a Hostinger VPS connects in one click),
  Cloudflare, Hostinger; statuses, certificate and domain expiry, links domain -> server -> site -> app -> repository;
  standard recipes to put a site online, create a PostgreSQL database or an S3 bucket (`maxxing infra`).
- **E-mail** (optional) - your IMAP/SMTP mailboxes in a simple client (read, sort, search, reply, forward, drafts),
  sent through each mailbox's own server, capped per day; Claude sorts them and prepares drafts (`maxxing mail`)
- **Team** (optional) - chats with other Harness users (direct messages, groups, files, polls), server to server
  through a one-time invitation; Claude summarizes the messages you pick; any message can go to a session.
- **Agents** (optional) - lasting roles inside a topic (a writer, an order handler, a monitor) with their own role,
  memory and character, started by hand, a schedule, a webhook, a notification, their Telegram thread or another
  agent; a daily budget, outside text kept as data, approvals (also on Telegram), Claude Code's sandbox; ready-made
  agents and Claude Code agent files (`maxxing agents`); agent groups: 2-6 agents of a project in one conversation
  with you, answering in turn and handing work over with `@name`, with a shared folder. Agents that run alone:
  a readiness check with fixes, they ask once for a missing key or device, come back later by themselves, ask you
  to review their work, and their role changes are traced (`maxxing agents check|need|later|ask|teach`).
- **Harness Browser** (optional) - a Chromium on your server for sites without an API, driven by Claude and watched
  live (take over, hand back); profiles with their own sign-ins and sites, exits by a phone (Tailscale), a rented
  proxy or WireGuard instead of the server's data-center address; Claude asks you for captchas and sign-ins
  (`maxxing browser`).
- **Devices** (optional) - Claude uses your own computers (Windows, Mac, Linux) and Android phones through the
  Harness Link app: screen, clicks, typing, apps, plus a terminal, files and video renders on your computer; it
  follows your active window and updates in one click; View only or Control per device, chosen projects and agents, watched
  live (take over, hand back); Claude asks you for passwords and codes, and a secret you type goes straight to
  Settings -> Keys without Claude seeing it (`maxxing devices`).
- **Engines** - one coding agent runs the whole of Harness: Claude Code by default, Maxxing Code (beta), Codex, OpenCode, Kimi Code, DeepSeek Harness, Qwen Code, GitHub Copilot CLI, Mistral Vibe, Grok Build or Antigravity (beta) with
  a ChatGPT subscription or a provider's key (OpenRouter, Anthropic, OpenAI); a capability matrix says what each engine
  does, what it cannot do is greyed and refused with the reason; Harness runs each engine as it is and declares what differs;
  skills and MCP servers are shared, and the rules of a beta engine hold inside the Sandbox (`maxxing engines`; adapters: `docs/dev/ENGINES.md`);
  several subscription accounts per engine, with an optional automatic switch at the usage limit, and a list of
  engines that carry on when the main one stops.
- **Jarvis** (optional) - one assistant to talk to who runs Harness: it creates projects and topics, hands work to
  sessions and agents, gets their answers back by itself (work board), gives a morning brief and tidies its memory
  every night (`maxxing jarvis`).
- **Webhooks and events** - automations without AI, made by asking Harness: URLs that services call (Stripe, Shopify,
  GitHub, forms, n8n / Make / Zapier, a phone Shortcut with files and an answer back) and "when a notification arrives,
  an agent or a cron job ends, do that"; run a script, call a URL (Discord, Slack, ntfy), store the data (CSV,
  widgets) or notify; signed, queued, replayable (`maxxing webhooks`).
- **Tasks** (optional) - kanban and list on a plain `tasks.json` that Claude can edit too; chains of tasks that
  start one after the other, each in its own session.
- **Crons** - shell commands or Harness prompts on a schedule, run history, Telegram reports; a prompt can run only
  when a check says there is something to do; a topic's sessions and jobs can run on another server of Infra.
- **Telegram** - built-in gateway: one thread per open session, the same sessions as the web UI, photos
  and files, voice notes, sign-in alerts.
- **Voice messages** - mic button in every session and Telegram voice notes, transcribed on your
  server (Whisper, private and free) or by Groq / OpenAI; a voice mode with a wake word of your choice.
- **Memory backup** - daily push to a private GitHub repository, whitelist, secret scanner,
  one-click restore, used by the installer to move to a new server.
- **Dashboard & extensions** - built-in widgets arranged on the grid itself, your own widgets as JSON cards and
  full pages, stored in your workspace so updates never touch them; an optional Windows layout turns the interface
  into a desktop with a dock and project spaces.
- **Claude can run the product** - skills to set it up, diagnose it, configure Telegram and
  backups, create jobs, manage tasks and write extensions.
- **Claude Code stays current** - the server updates the CLI by itself, only while nothing runs; Harness updates
  itself too and, when your customizations need adapting, opens the session that adapts them.
- **Ready for real work** - Node.js + Remotion (motion design videos), HTML -> PDF, ImageMagick,
  Scrapling (web scraping, JavaScript pages included), and skills for videos, PDFs, images, SEO
  audits and scraping, installed with the product.
- **Import from another agent** - a prompt for Hermes, Claude Code or OpenClaw, a zip, a preview:
  projects, topics, memory and skills arrive without overwriting anything. A trash with restore.
- **A workspace that explains and maintains itself** - default `system` project (help from the
  installed docs, guided updates with workspace upgrade notes, server administration, tasks,
  subscriptions inventory, extensions), an interactive 4-lesson `tutorial`, and a weekly update check
  on Telegram.
- **Secure by default** - one-time setup link, scrypt password, strict cookies, CSRF header,
  login throttling, HTTPS via Caddy or Tailscale, never bound to a public interface; the server is
  hardened at install (firewall with only SSH / 80 / 443 open, fail2ban, automatic security updates).
- English and French interface, dark and light themes, mobile friendly.

## Requirements

- A VPS with **Ubuntu 24.04** (tested: Ubuntu 22.04, 24.04, 26.04, Debian 12 and 13; Fedora 43 and Arch Linux in containers: systemd), x86_64
  or arm64, root access (or none: it then installs in your home folder). **2 vCPU, 4 GB RAM, 40 GB disk** recommended.
- A Claude subscription (Pro, Max or Ultra, connected with `claude setup-token`) or an Anthropic API key.
- For HTTPS: a subdomain pointing to the server, DNS only (or use Tailscale / an SSH tunnel).
- Optional: a Telegram bot (BotFather, Threaded Mode on), a Groq key for faster voice.
- A server dedicated to Claude is recommended: sessions run Claude Code with full permissions by
  default (configurable).

## Install

As root on the server (`sudo -i` first if you are logged in as another user):

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://get.harness-maxxing.com | bash
```

It asks three questions (access mode, domain, restore a backup), clones this public repository (no key, no token),
then installs packages, uv, Claude Code, the code, HTTPS with Caddy,
the server security (firewall, fail2ban, security updates) and the service in about a minute; the tools (Node.js,
Remotion, Scrapling and their shared Chromium) finish in the background. Every third-party download is a pinned
version checked against its checksum (`server/maxxing/deps.toml`, managed with `maxxing deps`). It ends with a
**one-time setup link**: open it, choose your password and follow the onboarding (language, Claude
connection, import from another agent, first project, Telegram, backup).

Unattended: `curl --proto '=https' --tlsv1.2 -fsSL https://get.harness-maxxing.com | ACCESS=domain DOMAIN=ui.example.com ASSUME_YES=1 bash`.
Updates come from this repository (`maxxing update`, or Settings -> Updates).

Other ways to install:

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://get.harness-maxxing.com | REPO=you/your-fork BRANCH=main bash   # from your fork (updates from it)
bash /path/to/harness-maxxing/install.sh       # from a local copy (a clone with web/dist): no download, updates = a newer copy
```

No key and no account. Servers installed with a key before 2.0.0a87 switch to the public git repository by
themselves.

An anonymous counter (once a day: a random id, the version, the system and a few health codes; no name, no IP, no
content) is on by default; turn it off in Settings → Profile, or with `MAXXING_NO_TELEMETRY=1` (or `DO_NOT_TRACK=1`)
in the service environment - see [docs/user/23-license.md](docs/user/23-license.md#saying-hello-optional).

**Without root**: the same command as a normal user (everything in your home folder, no system change).
**macOS** (13 or later, no `sudo`): the same command in the Terminal; the service starts when you sign in and sleeps with the Mac.
**Windows 10 / 11** (through WSL 2), in PowerShell:

```powershell
irm https://raw.githubusercontent.com/makushingu/harness-maxxing/stable/install.ps1 | iex
```

Day-to-day: `maxxing status`, `maxxing doctor`, `maxxing update`. Remove: `maxxing uninstall` (Windows: `uninstall.ps1`, same address).

## Documentation

User documentation is on [harness-maxxing.com/docs](https://harness-maxxing.com/docs/) (6 languages), in [`docs/user/`](docs/user) and inside the app (the book icon at the bottom of the sidebar, also linked from Settings -> About):
[welcome](docs/user/01-welcome.md) · [installation](docs/user/02-installation.md) ·
[onboarding](docs/user/03-onboarding.md) · [sessions](docs/user/04-sessions.md) ·
[memory](docs/user/05-memory.md) · [crons](docs/user/08-crons.md) ·
[telegram](docs/user/09-telegram.md) · [backup](docs/user/10-backup.md) ·
[widgets](docs/user/12-dashboard-widgets.md) · [pages](docs/user/13-page-extensions.md) ·
[security](docs/user/15-security.md) · [troubleshooting](docs/user/16-troubleshooting.md) ·
[CLI](docs/user/17-cli-reference.md) · [files](docs/user/06-files.md) ·
[settings](docs/user/11-settings-and-keys.md) · [customizing](docs/user/20-customizing.md) ·
[import](docs/user/21-import.md) · [tools](docs/user/22-tools.md) · [license](docs/user/23-license.md) · [notifications](docs/user/24-feed.md) · [starter projects](docs/user/25-starter-projects.md) ·
[webhooks](docs/user/37-webhooks.md) · [events](docs/user/38-events.md) · [themes](docs/user/39-themes.md).

Developers: [`docs/dev/PLAN.md`](docs/dev/PLAN.md) (architecture), [`docs/dev/API.md`](docs/dev/API.md)
(HTTP contract), [`docs/dev/INTERNALS.md`](docs/dev/INTERNALS.md).

```bash
cd server && uv sync && uv run pytest        # server
cd web && npm ci && npm run build            # web UI (web/dist is committed)
scripts/ui-check.sh                          # a real browser clicks through the built UI (mock backend)
```

## Open source

Harness Maxxing is free software under the [GNU Affero General Public License v3 only](LICENSE) (AGPL-3.0-only),
an OSI-approved open source license. Everything is free, for everyone: individuals, companies and organisations.

**You can**
- use it for any purpose, personal or professional, in one company or many;
- read, copy, modify and fork the code;
- redistribute it, changed or not, and sell services around it (installation, hosting, support).

**In return (AGPL)**
- keep the license and the notices ([NOTICE.md](NOTICE.md)) with every copy, and mark modified versions as modified;
- share the source code of your modified version with its users, **including users who reach it over a network**
  (a hosted Harness Maxxing must offer its source).

**The name is not part of the license.** "Harness Maxxing" and "Makushingu" and their logos are trademarks: a fork
needs its own name and logo. Saying that your work is based on Harness Maxxing is fine. See
[TRADEMARKS.md](TRADEMARKS.md).

## Contributing

Bug reports, ideas and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first (open an issue
before a feature, tests, changelog, `web/dist`), sign the [Contributor License Agreement](CLA.md) (one comment on
your first pull request) and follow the [Code of Conduct](CODE_OF_CONDUCT.md). Security issues: see
[SECURITY.md](SECURITY.md), never a public issue.

## Community and support

- **Discord**: [join the Harness Maxxing server](https://discord.com/invite/jnSDSdvyQ2) for questions, tips and news.
- **Bugs and ideas**: [GitHub issues](https://github.com/makushingu/harness-maxxing/issues) (security issues: see
  [SECURITY.md](SECURITY.md)).
- **News**: [@HarnessMaxxing](https://x.com/HarnessMaxxing) on X and the [changelog](CHANGELOG.md).
- **Inside the app**: the topic `system/help` answers from the installed docs, and `maxxing doctor` checks the server.

## Support the project

Harness Maxxing is free; donations fund its development: [harness-maxxing.com/donation](https://harness-maxxing.com/donation).

## Installation and management

Want the authors to install, host or run Harness Maxxing for your team? Ask for a quote at
[harness-maxxing.com/pricing#enterprise](https://harness-maxxing.com/pricing#enterprise).

## Kokpit Hub collaborators

- [Taz (extrapirattaz)](https://github.com/extrapirattaz): author of Kokpit Hub.
- Claude: co-author.

## License

[GNU Affero General Public License v3 only](LICENSE) (AGPL-3.0-only), with the additional terms of
[NOTICE.md](NOTICE.md). Copyright (C) 2026 Harness Maxxing - FEU and RomainPlus. Names and logos:
[TRADEMARKS.md](TRADEMARKS.md).

Third-party code and fonts shipped or installed with Harness Maxxing keep their own licenses (MIT, BSD, Apache,
ISC, SIL Open Font License...): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Harness Maxxing runs the official Claude Code CLI with your own Anthropic account or API key; it
does not ship, proxy or share credentials. "Claude" is a trademark of Anthropic; this project is
not affiliated with Anthropic.
