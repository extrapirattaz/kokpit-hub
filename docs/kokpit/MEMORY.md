# Memory choice

`maxxing kokpit memory [files|kno|off]` sets `memory_provider` in the server's `config.json`.

| Provider | What a session gets |
|---|---|
| `files` (default) | Harness Maxxing's `memory.md` files, exactly as upstream |
| `kno` | a KNO vault through the `kno` MCP server (KNO is a separate local memory tool, not public yet) |
| `off` | no memory between sessions |

With `kno` or `off`:

- the `@memory.md` line of each `CLAUDE.md` in the workspace becomes a comment, and `files` puts it back;
- the memory of parent folders is no longer added to the turn;
- the automatic memory review is off;
- every turn is told not to read or write `memory.md`.

Still to do by hand: turn off the **Memory compaction** job (Crons page), which would otherwise keep running.

With `kno`, the `kno` program must be installed on the server (`--kno-bin` if it is not on the PATH) and `--vault` must
be its vault folder. If the MCP server cannot be registered, nothing changes.

A KNO vault is a folder of Markdown notes, searched by keywords (BM25) and by meaning, so an existing notes folder can
be used as a vault.
