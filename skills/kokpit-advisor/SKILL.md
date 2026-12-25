---
name: kokpit-advisor
description: Plan a piece of work before doing it - which model and engine does each step, what runs locally, and a mandatory independent review - then run the plan once the owner agrees. Use when the user asks which model to use, for an adviser, a workflow or a plan across several models, "auto" mode, or wants a result checked by another model.
---

# Kokpit adviser

Answer in the owner's language. Plan first; start nothing before the owner says go.

## 1. Look before recommending
- Local models really installed: `maxxing local-models status` (name, kind, engine).
- Engines and cloud models set up on this server: `maxxing status`. Cloud models run through their own CLI
  (Claude Code, Codex, OpenCode), signed in by the owner; never ask for their keys.
- Only propose what is there. Say what a missing piece would add, do not install it unasked. Once the
  owner says yes: `maxxing engines install <engine>` (a harness), `maxxing local-models pull <name>` (a model).

## 2. Ground each choice
Use published results (model card, benchmark page) read now, or a measure made on this server, and give the source
and date. When there is none, write "not measured": **never invent a benchmark, a speed or a price.**

## 3. Show the plan
A numbered list, then the same steps as a Mermaid graph. For each step: what it does, model and engine, local or
cloud, one line of why, what it receives and what it must hand over.

Rules of every plan:
- Local first when a local model is good enough; say plainly when it is not.
- Private data stays on local models unless the owner says otherwise.
- The last step is a **review by a different model** from the one that produced the work, on the same revision. It
  reports findings; the author fixes; the review runs again. The review is never removed from a plan.
- Read-only steps that do not depend on each other may run at the same time; two steps never write the same files.

The owner changes the plan by saying so ("use Qwen for the code"): show what changed, keep the review step.

## 4. Run it
One session per step that needs its own model: `maxxing sessions new <project>/<topic> "<brief>" --title "<step>"
--model <model> --report-to me`. A brief names the files, what "done" looks like and what to hand back. A local model
used for one answer can also be called through the gateway (`maxxing local-models status` gives its address).

Report each step as it ends, and at the end: what was produced, what the review found, what was fixed, what is left.
A step that could not run is said so: the work stays "to be checked".
