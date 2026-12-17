# Kokpit apps

Each app is a window on **your** server: it asks for the address once, then shows it. No account, no third party.

| Platform | Build | Choose another server |
|---|---|---|
| Android 11+ | `python apps/android/build.py` (needs `ANDROID_HOME` and a JDK 11+); add `--member` for the member edition | Back button |
| Windows 10/11 | `cargo build --release --manifest-path apps/windows/Cargo.toml` (needs Rust; uses the WebView2 runtime); add `--features member` for the member edition | start with `--change` |
| Linux | nothing to build: `bash apps/linux/kokpit.sh` (`--install` adds it to the menu) | `--change` |
| iPhone, iPad | open the page in Safari, then **Add to Home Screen** | |

- The Android APK is written to `apps/android/dist/Kokpit.apk` and signed with a key created on first use in
  `~/.kokpit-hub/`. Keep that folder: an update must be signed with the same key.
- The Windows program is `apps/windows/target/release/kokpit.exe`. It is not signed: Windows may warn.
- Two editions on Android and Windows. **Complete** (`Kokpit Hub`): Android opens the whole app; on Windows the owner can open the control room instead of the
  member page, with a tick box. **Member** (`Kokpit`, `Kokpit-Membre.apk` / `.exe`): only the member page, never the
  control room. They install side by side and keep their own settings. On Linux: `--owner` with `--change`.
- Agent on this computer (complete Windows edition): Machines -> *Agent on this computer* runs Claude Code or Codex,
  when installed on the PC, in a folder picked in the app's own dialog (remembered in `%APPDATA%\KokpitHub\folders.txt`),
  on a model of the server's Ollama (port 11434 of the server's address). The page can ask for nothing else: only these
  two programs, only a picked folder, the instructions on stdin. Claude Code edits files without asking but runs no
  command; Codex works in its Windows sandbox (writes in the folder only). See `apps/windows/src/runner.rs`.
- Folders kept in sync (complete Windows edition): Machines -> *Folders kept in sync with the server*, one switch per
  picked folder. Its copy is `~/Kokpit-PC/<computer>/<folder>` on the server. Every 15 s while the app is open, each
  side gets what changed on the other. Rules:
  - a file removed on one side is moved to `.kokpit-corbeille/<date>/` on the other, never deleted;
  - changed on both sides: the PC keeps the server's version beside it, `name (serveur YYYYmmdd-HHMMSS).ext`;
  - files over 32 MB, links and the folders `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `target` stay
    out; the page shows how many files were left out;
  - the app reads and writes only inside a folder picked in its own dialog (`apps/windows/src/files.rs`); the
    server only inside `~/Kokpit-PC` (`server/maxxing/kokpit_sync.py`).
  Turning the switch off stops the sync and keeps both copies.
- The Android app trusts the certificate authorities installed on the phone, for a home server with its own CA.
- Dictation: the Android app asks for the microphone the first time the page needs it, for its own server only.

Upstream's `android/` folder is something else (Harness Link: it lets the server control a phone).

## Tried

Android 15 emulator and Windows 11 against a test server; the Linux script with a stand-in browser. Not tried on a
physical phone, on iOS, or on a Linux desktop.
