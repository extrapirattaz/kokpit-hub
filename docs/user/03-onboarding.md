---
section: Getting started
---
# First start

The installer prints a **one-time setup link** (`http://192.168.1.20:8787/setup?token=...`). Whoever has the link can
claim the Hub, so keep it private. Lost it? Run `kokpit setup-link` on the server.

No account anywhere else, no key and no coding tool is needed for any of this.

1. **Administrator account** – a name, an e-mail (kept on your server, nothing is ever sent to it) and a password of 12
   characters or more. It is the account that decides for the others.
2. **Language & time zone** – eight languages, and the time zone of the scheduled jobs.
3. **Your machines** – Kokpit looks at what each machine can do and advises a role: AI server, main computer, NAS,
   rented server. Change it if it does not fit. **Search the home network** finds the others; the Windows app finds this
   Hub by itself when both are on the same network.
4. **Local AI** – the engines already running on this machine (Ollama, LM Studio, llama.cpp, SGLang, vLLM, LocalAI) and
   their models are found and kept as they are: pick the one new conversations start on. No AI yet? Kokpit lists the
   models that fit this machine, and installs Ollama with the first one you take.
5. **Harnesses** – the program that puts the AI to work: it reads your files, writes code, runs commands. Install one or
   several. Each is its publisher's official program, on this server, on your Windows computer, or on both.
6. **Ready** – your workspace opens: a few advisers are there, no project and no conversation yet.

You can leave and come back: it resumes where you stopped, and every step also exists in Settings.

## What to do first

- **Work → New project**: a folder of the server, or of your Windows computer.
- **Ask the guide**, the first adviser: it knows the app and can prepare most settings with you.
- **Settings → Import**: one button brings the skills, connections (MCP) and plugins of the Claude Code and Codex already
  on this server or on your PC, to every harness that accepts them. Pressing it again never breaks nor doubles anything.
- **Settings → KNO**: connects your KNO memory, so that every harness reads and writes the same notes.
- **People**: an account for each person of the house, with what it may use.

## From a terminal

`kokpit` on the server opens a menu: a harness, then a model, and the harness's own interface opens on it.
`kokpit doctor` says what works, what does not, and how to fix it.
