---
section: Getting started
---
# Welcome to Kokpit Hub

Kokpit Hub is one self-hosted app for your AI work, on your own machines, with local models. From a browser, a Windows
program or an Android phone, you talk to your models, give them projects to work on with the real coding tools (Kokpit
Code, Codex, OpenCode, GitHub Copilot CLI, Qwen Code, Pi, DeepSeek Harness, Mistral Vibe), and make agents that work alone.

Everything runs at home: no account, no key, no counter. Your conversations and files stay on your machines. The Internet
is used for updates, downloads and what you ask an agent to look up - see [License](license#what-leaves-your-server).

New here? [First start](onboarding) explains the few screens you just saw. The guide, the first of the **Advisers**, answers
any question about the app.

## The menu

| Page | What it is for |
|---|---|
| **Home** | your machines, your agents, what is running |
| **Overview** | the connection, the machines, the services of the server and its administration |
| **Chat** | talk to a model, simply. **Tools & Internet** lets it search the web, run commands and make files in a sandbox deleted with the conversation |
| **Work** | your projects and their conversations: a harness works in the project's folder - see [Sessions](sessions) |
| **Mixte** | one task in words, cut into steps, each on the installed model that suits it best |
| **Agents** | lasting roles that work alone, on a schedule or when you write to them - see [Agents](agents) |
| **Advisers** | ready to answer in every project, each with a face and a speciality; one click makes one an agent |
| **People** | the accounts of your Hub and what each one may do - see [People](people) |
| **Machines** | every computer: its role, what it is for, its processor, memory, disks, graphics cards |
| **SSH** | the connection of the Windows app to the server: terminal, services, a folder shown live - see [Your Windows computer](windows) |
| **Local models** | every model and engine found, to talk to, install or remove - see [Local models](local-models) |
| **Connectors** | services your agents may use (GitHub, Notion, Google...), messaging, plugins and skills |
| **Files**, **Git** | the files of your projects; your repositories, their branches and pull requests |

## The three modes

At the top of the page:

- **Normal** shows everything.
- **Project** shows one project and nothing of the others: its conversations, agents, files, connectors.
- **Infinite** is an encrypted chat that leaves nothing, with or without a sandboxed computer, unless you save it behind a
  passphrase.

## In a project

Under the message box you choose, for this conversation:

- the **harness**, and where it runs: this server or your Windows computer - see [Harnesses](engines);
- the **inference engine** and the **model**, with the context the engine really gives;
- the **permissions**, the harness's own, automatic by default;
- the **terminal**, which opens the harness's own interface.

## Words used here

| Word | What it is |
|---|---|
| **Harness** | the program that puts a model to work on files and commands (Claude Code, Codex...) |
| **Inference engine** | the program that runs a model (Ollama, SGLang, vLLM, llama.cpp...) |
| **Workspace** | the folder of the server that holds your projects |
| **Topic** | a sub-folder of a project: one stream of work. Every conversation is in one |
| **Memory** | text files read at each start, `CLAUDE.md` (instructions) and `memory.md` (what was learned), and KNO when it is connected - see [Memory](memory) |
| **Skill** | instructions a harness reads when they are useful - see [Skills](skills) |

## Next steps

1. [Harnesses](engines): install another one, choose its permissions, on the server or on your PC.
2. [Local models](local-models): add a model.
3. [Sessions](sessions): everything a conversation can do.
4. [Security](security): who can reach your Hub, and how to protect it.
