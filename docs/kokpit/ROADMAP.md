# Roadmap

Rule for every step: new code goes in its own `kokpit_*` files (`web/src/features/kokpit/` for the interface) and
upstream files get the smallest possible hook. `web/dist` is committed with each change of the interface: the server
serves the shipped build.

| # | Step | Where it is | State |
|---|---|---|---|
| 1 | Memory choice (files, KNO, off) | `server/maxxing/kokpit_memory.py` | done |
| 2 | Members, devices, restrictions | `kokpit_access.py`, `api/kokpit.py` | done |
| 3 | Dashboard and member page | `kokpit_web/` | done |
| 4 | Local models for members | `kokpit_chat.py` | done |
| 5 | Model adviser with mandatory review | `skills/kokpit-advisor/` | done, without a graph editor |
| 6 | Windows, Android and Linux apps | `apps/` | done, unsigned builds |
| 7 | Trial on a real server, KNO with a real vault | `install.sh` as a normal user | installed on Ubuntu 26.04, KNO connected |
| 7b | Machines and synchronisations | `kokpit_machines.py`, `/kokpit/admin` | done |
| 8 | Own name and logo in the control room | `web/src/i18n`, `web/scripts/gen-icons.py`, `web/index.html` | done; the command keeps `maxxing` |
| 9 | Mixte graph editor, menu link to the dashboard, voice on the member page | `kokpit_graph.py`, `kokpit_web/mixte.js`, `templates/workspace/extensions/kokpit` | done |
| 10 | Image creation on the local ComfyUI | `skills/kokpit-creation` | done |
| 11 | Remote desktop, NAS role, member agent sessions | | to do |
| 12 | People menu (nickname, priority queue, hours, minutes a day) and member editions of the apps | `kokpit_access.py`, `kokpit_chat.py`, `apps/` | done |
| 13 | One app: a single menu (Home, Talk, Projects, Mixte, Agents, People, Machines, Local models, Files); guides, tours, starter packs, topics, newsletters, Telegram and extension widgets removed; onboarding in 3 steps | `web/src/components/shell/`, `web/src/features/kokpit/`, `web/src/pages/` | done |
| 14 | Projects = a server folder linked to a KNO project (one-click KNO connection), local models in every conversation and in Mixte, owner's name, e-mail and phone kept on the server and told to local models only | `kokpit_projects.py`, `api/kokpit.py`, `sessions/runner.py`, `api/engines.py` | done |
| 15 | Project mode: one tab per project, its folder kept the same on every computer, two helpers (ideas, questions about the project) | `web/src/features/kokpit/projectMode.ts`, `ModeBar.tsx`, `ProjectPage.tsx`, `kokpit_project_tools.py` | done |
| 16 | 1.0: first start in a few screens, each harness's own permissions, harnesses on a Windows computer, sync per project, one-button import, new versions of the harnesses tried before they are used | `kokpit_first.py`, `pc_run.py`, `harness_check.py`, `harness_update.py`, `web/src/pages/onboarding/FirstSteps.tsx` | done |
| 17 | Harnesses on a Mac or another Linux computer (only Windows today) | `devices/runs.py`, `link/run.go` | to do |
| 18 | Signed Windows program | `apps/windows` | to do: needs a certificate |

Members are kept outside the control room on purpose (own cookie, own routes) instead of filtering the owner's routes:
a route added upstream cannot open by mistake. If members ever need agent sessions, they need a session confined to
their own folder, without the owner's memory, connectors or keys, and that must be proven first.
