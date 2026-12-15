# Roadmap

Rule for every step: new code goes in its own `kokpit_*` files, upstream files get the smallest possible hook, and
`web/dist` is not committed (it would conflict at every upstream update).

| # | Step | Where it is | State |
|---|---|---|---|
| 1 | Memory choice (files, KNO, off) | `server/maxxing/kokpit_memory.py` | done |
| 2 | Members, devices, restrictions | `kokpit_access.py`, `api/kokpit.py` | done |
| 3 | Dashboard and member page | `kokpit_web/` | done |
| 4 | Local models for members | `kokpit_chat.py` | done |
| 5 | Model adviser with mandatory review | `skills/kokpit-advisor/` | done, without a graph editor |
| 6 | Windows, Android and Linux apps | `apps/` | done, unsigned builds |
| 7 | Trial on a real server, KNO with a real vault | `install.sh` as a normal user | installed on Ubuntu 26.04; KNO to do |
| 7b | Machines and synchronisations | `kokpit_machines.py`, `/kokpit/admin` | done |
| 8 | Own name and logo in the control room | branding settings | to do: the upstream license does not allow its name for a fork |
| 9 | Graph editor, menu link to the dashboard, voice on the member page | | to do |

Members are kept outside the control room on purpose (own cookie, own routes) instead of filtering the owner's routes:
a route added upstream cannot open by mistake. If members ever need agent sessions, they need a session confined to
their own folder, without the owner's memory, connectors or keys, and that must be proven first.
