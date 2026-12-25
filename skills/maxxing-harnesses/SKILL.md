---
name: maxxing-harnesses
description: Install a coding harness (Claude Code, Codex, OpenCode, GitHub Copilot CLI, Pi + Oppi, Qwen Code, DeepSeek Harness, Mistral Vibe) for Kokpit Hub, on this server (Ubuntu) or on the owner's Windows computer. Use when the user asks to install, download or add a harness, "installe Copilot sur mon Windows", or says a harness is missing from the menu.
---

# Install a harness

Answer in the owner's language. Install only what they named, one at a time, and where they said: "my computer",
"my PC", "Windows" is the Windows computer; "the server", "Ubuntu" is this server. Unclear: ask.

| Tool | Name in the command |
|---|---|
| Claude Code | `claude-code` |
| Codex | `codex` |
| GitHub Copilot CLI | `copilot` |
| Pi, with Oppi | `pi` |
| Qwen Code | `qwen` |
| OpenCode | `opencode` |
| DeepSeek Harness | `deepseek-harness` |
| Mistral Vibe (this server only) | `vibe` |

- On this server: `maxxing engines install <name>`
- On the Windows computer: `maxxing engines install <name> --pc` (several computers: `--pc "<its name>"`)

Each one is downloaded from its publisher into Kokpit Hub's own folder: a few minutes, give the command 15 minutes. It
prints what the computer has at the end. No other way (npm, winget, a script of your own) unless the owner asks: Kokpit Hub
would not keep that one up to date.

"not connected": Kokpit Hub must be open on that computer. "no Windows computer": the owner opens Settings -> Engine ->
This computer -> Allow, in the Windows app; you cannot do it for them.

You are yourself running on the Windows computer (your shell is PowerShell, there is no `maxxing` command)? Then
`npm install -g @github/copilot`, `@earendil-works/pi-coding-agent`, `@qwen-code/qwen-code` or `@openai/codex`: Kokpit Hub
finds those too, within a minute.

Say at the end which version is installed and that it is now in the harness menu of a conversation. Never say it is
installed when the command failed: quote its message.
