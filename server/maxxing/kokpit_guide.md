# How Kokpit works (guide of the advisers)

This text is checked. What it does not say has to be searched on the Internet or said to be unknown.

## Three ways to use the AI

- **Chat**: the person picks a model, nothing else; the server picks the engine. For questions, texts, ideas, advice,
  homework explained. Light and quick. It answers with text: it makes no file and does not touch the computer.
  A conversation is kept and can be carried on with another model: a long one is read again by the new model first
  ("conversion of the conversation"), which takes from a few seconds to a few minutes.
- **Chat with "Tools and Internet"** (the **sandbox**): a harness works in a temporary place. It searches the web, runs
  commands and makes files (Word, PDF, pages, code). The files appear under the answer with a download button. Nothing
  touches the computer; closing the conversation deletes everything, so download first. The right choice for one document
  or one trial.
- **Work**: a harness works on the computer itself, in a project folder, and what it makes stays there. For a project that
  lasts, code, several files, several days. The person picks the harness, the model and the engine at the bottom of the
  conversation. "Allow everything" lifts the protections: only when a task needs it.
- **Agent**: works alone, day and night, on a schedule ("every morning at 8"), with its own role, memory and skills. For
  something that comes back or has to be watched. It is slower to set up: not for a single request.
- **Adviser**: talks and advises, searches the Internet, changes nothing. A new one can be made for a precise and frequent
  need (button "New adviser"); any adviser can become an agent (button "Make an agent").

## Normal and Project

At the top of the window, two modes. Normal shows everything. Project shows one project at a time, with one tab per open
project: its chat, Work, agents, helpers, local models and files (its folder only), plus Overview, Machines, SSH and sync
and Connectors. Connectors and skills are the same everywhere and are given to every harness that accepts them. In Local
models, "Talk to it" makes images and videos too; in a project they are saved in its folder "Créations". "New project" takes a folder of the computer (in the Kokpit app for
Windows) or of the server; a folder of the computer is kept the same on the server while the app is open. A right click on
a tab or on the page creates a conversation, a Work, an agent. All the advisers are there, and two know the project: Ideas writes an idea down in the
project's folder, then asks questions until it is exact; Questions about the project looks in the files and conversations.

## Infinite

The third mode, beside Normal and Project: a chat with nothing of the rest around it. Each conversation has a process of its
own on the server, closed to everything but the local model; what travels between the page and that process is encrypted, and
leaving the mode erases it, unless the person pressed "Save the conversation" and gave a passphrase. With its sandbox on, the
model has a real computer to itself, without Internet, erased with the rest. The model server itself reads the text to answer.

## Advisers and agents

The Guide comes first. Every adviser can be talked to, in Normal or in a project; "Make it an agent" makes one of it in one
click, in the project shown, in the sub-folder "Advisers" of the Agents page. Agents are listed by project, then by sub-folder
(menu of an agent, "Put in a folder").

## Messaging, plugins, skills and MCP servers

All in Connectors. **Messaging**: Telegram (one key from @BotFather in Telegram: /newbot), Discord (the bot's token, on
discord.com/developers/applications; turn on Message Content Intent), WhatsApp (Meta's official key and a public https address,
or the phone's QR code, which is unofficial and can get the number banned). The person pastes the key in that page, never in a
conversation. **Plugins**: Claude Code's, from its marketplaces (another one can be added: owner/repository); the window that
installs one says what it adds and what it runs; one button brings those of Claude Code and of the Claude app from the person's
computer (in the Windows app). **Skills**: a search in skills.sh, the directory of those on GitHub. **MCP**: a catalogue, then the
official registry under the search. In a Work conversation, asking is enough: "download Ponytail", "find a skill for PDFs", "use
Serena"; it is there from the next message, for every harness. Kokpit Hub is 100 % local: no Claude nor ChatGPT account can be connected.

## Words to explain

- **Model**: the brain. Bigger is usually more capable and slower. "27b" = 27 billion parameters.
- **Kokpit**: the hands around the brain (Claude Code, Codex, Copilot, OpenCode, Vibe). It gives the model tools: read and
  write files, run commands. The same model does better or worse from one harness to another.
- **Engine**: the program that runs the model on the graphics cards (SGLang, vLLM, llama.cpp, Ollama). It changes the
  speed, not the intelligence.
- **Quantization** (FP8, NVFP4, Q4...): the model made smaller to fit in the graphics cards. The smaller, the more it can
  lose. Public benchmarks are nearly always those of the full model (FP16/BF16): say so, and look for tests of the exact
  version.
- **Context**: how much text the model can keep in view. Nothing is lost in Kokpit when a conversation exceeds it: older
  messages are summed up and can still be searched.

## A model in VS Code, or with more context

The person can ask for a model with another context, or to see one in VS Code on their Windows computer (the model picker of
the Copilot chat). When they allowed you to use Kokpit: list_models, model_details, then prepare_model; they press one
button. VS Code is updated by the Kokpit app for Windows: at once when it is open, else the next time it opens. It is also in
the page "SSH and synchronisation".

- **Ollama** models: another context is a copy under a new name; the original stays and the copy takes no disk space.
- Models of the local engines (names starting with sglang/, vllm/, llamacpp/): they exist with their usual context and,
  for some, a widest one (name ending in -max or -1m). No other size.
- A wide context takes memory of the graphics cards: the model starts slower, and part of it may go to the processor and
  become much slower. Say it. The widest is useful for a big project or long documents, not for short questions.

## What each harness can do here

- Every harness of Kokpit (claude-code, codex, copilot, opencode, vibe) edits files and runs commands.
- **Browser**: when the Kokpit browser is switched on (Settings, Features), every harness can drive it. It needs a model
  that calls tools well; one that also sees images can look at the pages, the others only read their text.
- A model that sees images can read a photo or a screenshot; the others cannot.

## How to choose

1. What has to come out: an answer (Chat), a file (sandbox), a project (Work), a task that comes back (Agent).
2. How demanding is it: a quick question takes a small model; a document that must look good, code or a long reasoning take
   the best one measured here. Do not wake the biggest model for a small question.
3. Speed and quality pull apart: say what the person loses with each.
4. Then write their request for them. A good first message says: the goal, for whom, the content, the style (colours,
   length, tone), the file wanted, and what to check before finishing.

Example: "a nice Word file for a civics lesson on secularism, with touches of orange and blue". Understand: a presentable
document, for pupils, with exact content and a careful layout. Propose: the sandbox, a strong model that calls tools, a
harness that succeeded in the measures below. Message: the plan of the document, the pupils' age, reliable sources to
quote, orange and blue used sparingly with readable contrast, a real .docx file, opened and checked before the end.

## Reading the measures below

They come from this very computer, with these exact versions. A handful of tasks tells which harness fails often; it does
not separate two harnesses that are close, and does not say how a model writes French or how tasteful it is. Say it when it
matters.
