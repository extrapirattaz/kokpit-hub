# Roadmap

Rule for every step: new code goes in its own `kokpit_*` files, upstream files get the smallest possible hook, and
`web/dist` is not committed (it would conflict at every upstream update).

| # | Step | Where it goes | Done when |
|---|---|---|---|
| 1 | Memory choice (files, KNO, off) | `server/maxxing/kokpit_memory.py` | **done** |
| 2 | Own name and logo | branding settings, documentation | no upstream name or logo where a user sees the product |
| 3 | Users and their access | ASGI middleware in front of every route, **closed list** of what a non-owner may call (HTTP and WebSocket); one profile per signed-in device | a restricted user is refused everything not listed, proven by a test over every route |
| 4 | Device dashboard | own page served by the server: devices, profile, one switch per feature (work, code, terminal, files), allowed models, daily token limit | a blocked model or an exhausted limit stops the turn before it starts |
| 5 | Phone client for restricted users | a small chat page (PWA) using only the closed list, then the Android app | a family member can chat and nothing else |
| 6 | Local models in sessions | an Ollama provider next to the existing ones | a session runs on a local model with tools |
| 7 | Model adviser and workflow graph | port of the Auto IA logic, own page | a graph runs, with review by a different model |
| 8 | Windows app and Linux desktop | a window around the web interface | installable build |

Notes on step 3, because it protects the whole server:

- Sessions can run with full rights on the server, so a restricted user must be tied to chosen projects **and** to the
  sandbox permission mode. Hiding buttons is not a restriction.
- A list of blocked things would miss something: only a list of allowed things is acceptable.
- Until step 3 is done, everyone who signs in is the owner. Do not give your password to anyone else.
