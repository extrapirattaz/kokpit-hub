---
section: Using Kokpit Hub
---
# Harnesses

A harness is the program that puts the AI to work: it reads your files, writes code, runs commands and answers. Kokpit Hub
does not replace it: **it starts the publisher's official program, unchanged, and sits on top**. The model that thinks is one
of yours, on your network.

Three choices, separate, in every conversation: the **harness**, the **inference engine** (Ollama, SGLang, vLLM, llama.cpp,
LM Studio...) and the **model**. **Settings → Engine** says which harness is used when you choose nothing.

| Kokpit | Publisher | Its own permission modes, the default first |
|---|---|---|
| Claude Code | Anthropic | **Auto** (checked by your model, see below), Bypass permissions, Accept edits, Manual, Don't ask, Plan |
| Codex | OpenAI | **Approve for me**, Full access, Workspace write, Read only |
| GitHub Copilot CLI | GitHub | **Assisted**, Allow all, Manual |
| Qwen Code | Alibaba | **Auto**, YOLO, Auto edit, Default, Plan |
| OpenCode | open source | **Auto**, Plan |
| DeepSeek Harness | DeepSeek | **Full access**, Workspace write, Read only |
| Mistral Vibe | Mistral AI | **Auto approve**, Accept edits, Ask |
| Pi, with Oppi | open source | none: it has no permission system |

## Install one

**Settings → Engine**, open its tab, **Install**: the program is downloaded from its publisher into Kokpit Hub's own folder.
Yours, if you have one, is not touched. An agent can do it too, if you ask: `maxxing engines install codex`.

### On your Windows computer

In the Windows app, **Settings → Engine → This computer → Allow** once. Each harness then has two rows: this server, and
your computer. In a project that has a folder on the PC, the conversation's harness menu offers **Windows** and **Ubuntu**:

- on **Windows**, the harness runs on the PC, in the PC's folder, with your rights there; only the model is on the server;
- on **Ubuntu**, everything is on the server.

You can also ask an AI of Kokpit Hub: "install Copilot on my Windows". It runs `maxxing engines install copilot --pc`.

The app must stay open while a harness works on the PC. To have the same files on both sides, press **Synchronize** in the
project and choose the two folders.

## Permissions

The shield under the message box lists the harness's own modes, under its own names. What you choose is given to the harness
as it is. In an automatic mode the harness works alone and stops only for what looks risky.

**Who decides, in automatic mode?** Always something at home, never an outside service:

- **Codex, Copilot, Qwen Code**: their own automatic mode asks the conversation's model, so your local model.
- **Claude Code**: its own automatic mode asks Anthropic's servers, which do not answer for a local model. Kokpit Hub asks your
  model instead: a safe action that serves your request goes through; anything else is shown to you, with the reason.
- **OpenCode, DeepSeek Harness, Mistral Vibe, Pi**: they check nothing in their default mode.

**Is it safe?** Safer than allowing everything, less than a person who reads. A small model can be wrong, and a web page or a
file can try to fool it. For Claude Code, some actions are therefore never left to the model and always come to you:
administrator rights, keys and passwords, deleting outside the project, a script from the Internet run at once, overwriting a
shared Git history. For work that must not go wrong, choose a mode that asks, or read only.

## New versions

Publishers change their harness often. Kokpit Hub follows without ever leaving you with one that no longer works:

1. a new version, three days after it came out, is installed **on the side** while nothing runs;
2. it must do a **whole job** through Kokpit Hub: answer, run a command, finish;
3. it succeeds: it takes the place of the old one. It fails: the old one stays, you are told, and that version is not tried
   again.

**Settings → Engine** shows the version and the date it was last checked. **Check** runs that job now (a few seconds),
**Update** does not wait for the three days, and **Automatic updates** turns all of this off.

## In a terminal

The terminal button under a conversation opens **the harness's own interface**, the official one, with the model, the
permissions and the folder of that conversation. The first time, turn the terminal on with your password.

It is apart from the conversation: what happens in the terminal does not show in Kokpit Hub, and the other way round. Kokpit
Code opens on a copy of what was said so far; the others open a new conversation.

On the server, `kokpit` opens the same from a menu. `kokpit watch` follows an agent live.

## Change harness in the middle of a conversation

Pick another one in the conversation: it is given what was said and done so far, and goes on. Coming back to the first one
goes on with its own thread. What a harness cannot do is greyed, with the reason; nothing is run on another one behind your
back.

## What each one gets

- **Memory**: the instructions of the folder and of those above it, and KNO when it is connected.
- **Skills and connections (MCP)**: those of Settings, for every harness that accepts them. **Settings → Import** brings the
  ones of your Claude Code and Codex.
- **The model's whole context**: Kokpit Hub reads what the engine really serves and tells the harness. Click the gauge of a
  conversation to change it.

**Settings → Engine → Compare** shows, line by line, what each harness does with Kokpit Hub today.

## From a terminal

```
maxxing engines list                      the harnesses, the one in use, what is missing
maxxing engines install codex             install one on this server
maxxing engines use codex                 the harness used when nothing is chosen
maxxing engines model codex ollama/qwen3  its default model
```

## A harness of your own

An administrator can add one: a file `engines/<name>/engine.py` in the workspace, from a template of the developer docs
(`docs/dev/engine-template/`). **It is code that runs with the server's rights**: only add one you wrote or have read in full.
`maxxing engines test <name>` checks it in a temporary workspace.
