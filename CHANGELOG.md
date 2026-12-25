# Changelog

What changes for you in each version of Kokpit Hub. `kokpit update` prints the lines added since the version you have.

Kokpit Hub is a modified version of Harness Maxxing 2.3.0, whose own changes are in
[docs/dev/CHANGELOG-harness-maxxing.md](docs/dev/CHANGELOG-harness-maxxing.md).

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
