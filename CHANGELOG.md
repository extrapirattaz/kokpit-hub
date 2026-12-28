# Changelog

What changes for you in each version of Kokpit Hub. `kokpit update` prints the lines added since the version you have.

Kokpit Hub is a modified version of Harness Maxxing 2.3.0, whose own changes are in
[docs/dev/CHANGELOG-harness-maxxing.md](docs/dev/CHANGELOG-harness-maxxing.md).

## 1.2.1 - 2026-12-29

- **Security: a Sandbox could get out of its walls.** This concerns everybody who uses a Sandbox or an agent with limits. With
  Codex, OpenCode and every harness but Claude Code, a file left in the folder by one message could be run outside the walls by the
  next one. With Claude Code, the Sandbox could write to your other open conversations, which acted on it with your rights, and could
  read and change what the background commands of those conversations print. A file you attached could also be copied through a link
  made inside. All four are closed.
- **Security: what is yours stays yours in someone else's Sandbox.** This concerns you if you switched on "Work with tools" for a
  person (it is off by default). Their Sandbox could use your MCP servers, KNO included, and your paired devices. It also read your
  workspace memory, your skills and, with a local model, your name, e-mail and phone number. It gets none of this any more. Of your
  home folder, its commands now see the installed programs only, and a message that names a file (`@file`) no longer reads it.
- With Codex, OpenCode and the other agents that share one folder per agent, a command of that Sandbox could also read the other
  conversations of the same agent, yours included. Each of these Sandboxes now has a folder of its own.
- Their Sandbox reaches public websites and the one model it was given, nothing else: neither the other services of your server
  (Ollama and its model list, for instance) nor the devices of your home network, public IPv6 addresses included. It no longer sees
  your other disks either (`/mnt`, `/media`, `/srv`).
- Their conversations no longer reach your search, Jarvis, your messaging apps, nor the nightly review that writes your memory. If
  the option was on, look through your memory for lines you do not recognise.
- What their Sandbox asks the model for counts in their tokens of the day, also when they close it before the end.
- Pausing a person, taking "Work with tools" away or removing them now stops the answer being written, and nothing they left waiting
  runs. A person gets one answer at a time and three open Sandboxes at most; the oldest one closes when they open a fourth.
- Closing such a Sandbox also deletes the copy of the conversation that Claude Code kept. It stayed in your Claude Code folder until now.
  Files a command made read-only are deleted too, and a person can close their Sandbox at any hour.
- Their answer shows as soon as it is written, even when a command still runs in the background, and they can write again at once.
  A message that is refused stays in its field.
- With Claude Code, their Sandbox reads a public page with a command (curl) instead of Claude Code's own web tool, which could open
  a page of your home network.
- A local model no longer makes Kokpit ask openrouter.ai for its price.

## 1.2.0 - 2026-12-26

- Chat now includes project work. New conversations start in a temporary sandbox. Download the files you want to keep or copy them when switching to project work.
- The files of a sandbox go 14 days after its last message, never without a notification two days before. Archiving keeps them, deleting the conversation removes them. A continuation takes them along. Change the delay in Settings, under Trash.
- Continue an earlier chat with an editable selection of the first request and recent messages. Nothing is sent until you review the draft.
- Home brings machines, files and Git together. Find advisers and Mixte under Agents.
- Debug shows model activity, failed turns and services. Review a copied report before sharing it.
- Each engine groups requests for a loaded model and limits how often another request of the same priority can pass yours.

## 1.1.0 - 2026-12-25

New:
- **Stats mode.** Settings → Features → Model stats shows, live, what your local model does: tokens per second, time to the first
  token, tokens read, written and reused, how full its memory is, the graphics cards, and the detail of each call.
  [Show me](#show:stats)
- **"Download Ponytail", "find a skill for PDFs", "use Serena".** Say it in a conversation, with any harness: the model finds the
  plugin, the skill or the MCP server, installs it and tells you what it adds. It is there from your next message, in every
  harness, on the server and on your PC. A misspelt name is understood; when several things fit, it asks. Something made by a
  stranger waits for your yes, and an agent working alone installs nothing.
- **A terminal beside the conversation, on Ubuntu or on Windows.** The new Terminal button opens one on the server or on your PC,
  whichever the harness runs on, while a model works or after. No SSH to set up.
- **The plugins of the Claude app, in one click.** Connectors → Plugins: the import now brings those of the Claude app on your
  Windows computer too, not only those of Claude Code.
- **Find a skill.** Connectors → Skills searches the directory of the skills on GitHub and adds one for every harness. Those you
  added can be removed there. [Show me](#show:skills)

Better:
- The MCP servers that come inside a plugin work in every harness, not only in Claude Code.
- What you install while a conversation is open is there for its next message, without starting a new one.

## 1.0.0 - 2026-12-25

The first version made to be installed by anyone.

New:
- **A first start in a few screens.** Your administrator account, your machines (found by themselves, with a suggestion for
  the role of each one), the models and engines you already have (kept as they are) or one to install, the harnesses to
  download, and you are in. Nothing needs Claude Code to be set up.
- **An empty workspace.** Advisers ready to answer, no project, no conversation.
- **Each harness has its own permissions.** The shield under the message box lists the publisher's own modes, under their own
  names, automatic by default. "Allow everything" is one of them, no longer the only choice. Settings → Security and a topic's
  Permissions offer the same **Automatic**; the "Sandbox" they used to offer had no effect here and is gone.
- **Claude Code's automatic mode, at home.** Your model checks each action instead of Anthropic's servers; what looks risky is
  shown to you with the reason, and grave actions always are.
- **Harnesses on your Windows computer.** The official Claude Code, Codex and others work in a folder of your PC, with the
  models of the server. Choose Windows or Ubuntu in the harness menu.
- **Sync, project by project.** Pick a folder on the server and one on the PC: they stay the same, both ways.
- **The real harness in a terminal.** One button opens its official interface with the model, the permissions and the folder
  of the conversation, on the server or on the PC.
- **New versions of the harnesses, without surprise.** A new version is tried on the side with a whole job; it takes the place
  of the old one only if it works. [Show me](#show:engines)
- **One button to import** the skills, connections and plugins of your Claude Code and Codex, as many times as you like.
- **KNO in Settings**: connected to every harness in one click when it is installed.
- **People**: the account in use is framed in orange, with its devices.
- **Agents can install what they need**: harnesses, and models with one command.

Better:
- Claude Code answers sooner when a connection does not: it no longer waits for a silent MCP server.
- Claude Code and Codex work with every local engine that speaks their language (vLLM, SGLang, llama.cpp, LM Studio, LocalAI,
  Ollama): Kokpit asks the engine itself. A model that cannot be used is said, never replaced by another one.
- Long outputs of commands are given whole to the model, as in the official tool.
- The settings no longer speak of subscriptions: every model is yours.

Replaced:
- "Agent on this computer" and "Folders kept in sync" of the Windows app give way to the Windows harnesses and to Sync, in the
  project. Nothing is deleted; folders synced before no longer are until you choose them again.
