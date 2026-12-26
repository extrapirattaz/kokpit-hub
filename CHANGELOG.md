# Changelog

What changes for you in each version of Kokpit Hub. `kokpit update` prints the lines added since the version you have.

Kokpit Hub is a modified version of Harness Maxxing 2.3.0, whose own changes are in
[docs/dev/CHANGELOG-harness-maxxing.md](docs/dev/CHANGELOG-harness-maxxing.md).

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
