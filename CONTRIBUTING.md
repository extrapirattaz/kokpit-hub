# Contributing to Kokpit Hub

Thank you for helping. Kokpit Hub is open source: what you send is published under its license,
[AGPL-3.0-only](LICENSE) with the terms of [NOTICE.md](NOTICE.md), and you keep your rights on it. There is nothing to sign
([CLA.md](CLA.md) belongs to the original project, [Harness Maxxing](https://github.com/makushingu/harness-maxxing): it applies to
what you send there). This guide walks you from an idea to a merged pull request.

## 1. Open an issue first

- **Bug**: open a [bug report](https://github.com/extrapirattaz/kokpit-hub/issues/new?template=bug.yml) with the
  version (`kokpit status`), what you did, what you expected and what happened (`kokpit doctor` output helps).
- **Feature or bigger change**: open a [feature request](https://github.com/extrapirattaz/kokpit-hub/issues/new?template=feature.yml)
  and wait for a go from a maintainer **before** writing code. It saves you a pull request that cannot be merged.
- Small fixes (typo, obvious bug, a test) can go straight to a pull request.
- **Security issue**: never a public issue - see [SECURITY.md](SECURITY.md).

## 2. Fork and branch

1. Fork the repository on GitHub, then clone your fork:
   `git clone https://github.com/<you>/kokpit-hub.git && cd kokpit-hub`
2. Create a branch from `kokpit` named after the change:
   - `feat/<short-name>` for a feature (`feat/telegram-reactions`);
   - `fix/<short-name>` for a bug fix (`fix/cron-timezone`).
3. Keep one topic per branch and per pull request.

## 3. Development setup

Read [CLAUDE.md](CLAUDE.md) (development rules) and [docs/dev/PLAN.md](docs/dev/PLAN.md) (architecture). The HTTP
contract is [docs/dev/API.md](docs/dev/API.md), the module interfaces [docs/dev/INTERNALS.md](docs/dev/INTERNALS.md),
the UI rules [docs/dev/DESIGN.md](docs/dev/DESIGN.md): change the contract docs first, then the code.

- **Server** (Python >= 3.11, 3.12 recommended, FastAPI, [uv](https://docs.astral.sh/uv/)):
  ```bash
  cd server && uv sync && uv run pytest
  ```
  Tests never touch the real system: they use `MAXXING_STATE=/tmp/...`, a fake `claude` (`MAXXING_CLAUDE_BIN`),
  `MAXXING_SPAWN=direct`, `MAXXING_CRONTAB_FILE` and mocks for Telegram and GitHub (`MAXXING_TELEGRAM_API`,
  `MAXXING_GITHUB_API`). Never point a test at your real crontab, a real Telegram bot or a real install. Unset a
  `PYTHONPATH` that points at an installed copy before running the tests.
  A few need `ffmpeg`, `git` and Node.js 22, or root for the installer. `server/tests/kokpit_differences.txt` lists the inherited
  tests that describe what Kokpit Hub does differently on purpose: they are expected to fail.
- **Front** (Rust, `core/`; holds the port, starts Python behind it, see INTERNALS "maxxing.corelink"):
  ```bash
  rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl && python core/build.py
  ```
  `core/bin` is committed, like `web/dist`: rebuild it with every change of `core/src`.
- **Web UI** (React, TypeScript, Vite, Tailwind, Node 22 or newer):
  ```bash
  cd web && npm ci && npm run typecheck && npm run build
  ```
  Then `scripts/ui-check.sh`: a real browser clicks through the built interface on the mock backend (every page,
  computer and phone, English and French, about 4 minutes). It needs `uv` and a Chromium (the one Kokpit installs,
  or `MAXXING_E2E_CHROME=/path/to/chrome`).
- **Harness Link** (devices), only if you touched `link/` (Go) or `android/` (Kotlin):
  ```bash
  cd link && go test ./...
  cd android && ./gradlew testDebugUnitTest
  ```
- A dev server: `MAXXING_STATE=/tmp/hm-dev uv run maxxing serve --port 8801` (each contributor its own port
  8801-8809 and its own state folder).

### The `web/dist` rule

The built UI, `web/dist`, **is committed**: servers install and update without Node. So when your change touches
`web/` (sources, i18n, styles), run `npm run build` in `web/` and commit the resulting `web/dist` in the same pull
request. When it does not touch `web/`, do not commit a rebuilt `web/dist`.

## 4. Write the change

- Code, comments and docs are in **English**; the UI texts exist in eight languages (`web/src/i18n/`):
  add English and French at least; `python scripts/i18n_check.py` lists what the others miss.
- Stay product-neutral: no personal data, names, domains, tokens or server paths. Examples use `ui.example.com`,
  `acme`, `blog`.
- State writes are atomic (`config.write_json`); never block the event loop (`asyncio.to_thread`).
- Add or update tests for what you change. A bug fix comes with a test that fails without it.
- When you add or upgrade a dependency (Python, JavaScript, Go or Rust), run `python3 scripts/third_party_notices.py`
  (after `uv sync --extra voice` in `server/` and `npm ci` in `web/`) and commit the updated
  `THIRD_PARTY_NOTICES.md`. A new dependency must have a license compatible with the AGPL-3.0.
- Update the user docs page (`docs/user/`) of every visible change.

## 5. Changelogs

Every change updates **both** changelogs, under the top section (`## Unreleased` when there is one; maintainers
set the version at release time):

- `CHANGELOG.md` is **public**: shown in the app ("What's new") and by `maxxing update`. Write for users: what
  changes for them, in plain language, no internals. One bullet, a bold first sentence, then one or two short
  sentences. Example:
  `- **Voice messages sent after a quiet minute are always transcribed.** One sent at that exact moment could wait forever.`
- `docs/dev/CHANGES.md` is for maintainers: API, data formats, migrations, internals, tests added.

## 6. Open the pull request

1. Run the checks of step 3 for the parts you touched; they must pass.
2. Push your branch and open a pull request to **`kokpit`**. Fill in the template (tests, changelogs, `web/dist`).

Commits credit people only: no AI author, no "Generated with" signature, no `Co-Authored-By` naming an AI
(co-authoring people is fine). Once per clone, `git config core.hooksPath .githooks` turns on the `commit-msg`
hook that refuses them.

## 7. Review and release

The maintainer reviews the pull request. Expect questions and change requests; push new commits to the same branch. Once merged in
`kokpit`, it is what a new installation gets, and what `kokpit update` brings to the others.

A change that also makes sense for the original project is better proposed there first: Kokpit Hub follows its versions.

## What gets refused

- a feature without a prior issue agreed by a maintainer, or that does not fit the product (see the non-goals in
  [docs/dev/PLAN.md](docs/dev/PLAN.md));
- changes without tests, failing tests, or without changelog entries;
- a `web/dist` that does not match the sources (or a rebuilt `web/dist` with no web change);
- personal data, secrets, real domains or server paths in code, docs or tests;
- tests that touch the real system (crontab, Telegram, a real install);
- code you do not have the right to submit, or under a license incompatible with the AGPL-3.0;
- changes that weaken security defaults (binding to a public interface, disabling checks of downloads or
  signatures) without a strong reason agreed in an issue.

By contributing you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
