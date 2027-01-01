# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

`AGENTS.md` (imported above) holds the binding rules and the pipeline overview. This file adds the
commands and what differs on the Windows port.

## Commands

The Python environment is `uv sync --locked` (Python 3.12 or 3.13). On Windows the interpreter is
`.venv\Scripts\python.exe` wherever other docs say `.venv/bin/python`. The Windows selector and
speech code also need `--group full` (torch, transformers). `make` targets assume a Unix shell.

```powershell
uv sync --locked --python 3.12
.\.venv\Scripts\python.exe -m pytest -q tests/routing/test_fast.py            # one file
.\.venv\Scripts\python.exe -m pytest -q tests/vision/test_surfaces.py -k hidden # one case
.\.venv\Scripts\python.exe -m pytest --collect-only -q tests/vision           # list cases
.\.venv\Scripts\python.exe -m tools.checks.demo --lang en "open Notes"        # offline, fake desktop
```

Checks that CI runs (`.github/workflows/quality.yml`):

```powershell
uvx ruff@0.17.8 check              # downloads ruff: ask first if it is not cached
python tools/checks/sizes.py       # 300-line ratchet against tools/checks/sizes.json
python tools/checks/links.py       # documentation links
```

Other surfaces:

```powershell
cargo test --locked --manifest-path clients/windows/native/Cargo.toml   # add --features desktop-input
cargo test --locked --manifest-path clients/windows/wire/Cargo.toml
cargo test --locked --manifest-path clients/windows/transport/Cargo.toml
npm ci --prefix clients/windows/app; npm run build --prefix clients/windows/app
cargo test --locked --manifest-path clients/windows/app/src-tauri/Cargo.toml
```

- macOS client: `swift test --package-path clients/macos --filter <name>`.
- Website: `npm --prefix site run lint|typecheck|build`. Read `site/AGENTS.md` first: its Next.js
  version differs from common knowledge.

## Architecture beyond AGENTS.md

- `runtime/actions.py` (action lines) and `runtime/snapshot.py` (`Snapshot`, `Element`) are the two
  contracts. Deciders only emit lines; only the executor acts; only `runtime/safety.py` rates risk.
- The core talks to its clients over JSON lines (`protocol/airflow-protocol.v1.json`,
  `runtime/wire.py`, `runtime/server.py`). The schema and fixtures are shared by the Python, Swift
  and Rust tests, so a protocol change touches all three.
- Behavior and vocabulary live in `data/` (YAML and prompts), not in code.
- `documentation/ARCHITECTURE.md` is the detailed module-by-module reference. It is long: search it
  for the module you are changing.

## Windows port (`feat/windows-actions`)

README, AGENTS.md and ARCHITECTURE.md describe the macOS product and partly say Windows has no
host. On this branch it does, and it is a different, much narrower path than the macOS engine:

- `runtime/service_factory.py` returns `VoicePreview` (`runtime/host/windows/preview.py`) on win32
  instead of `runtime/service.py`. Typed requests go through `runtime/windowssay.py`.
- `runtime/host/windows/` is the Python host. It reaches the OS through the Rust DLL in
  `clients/windows/native` (`bridge.py`). The Tauri app in `clients/windows/app` drives the core
  through `clients/windows/transport` and `wire`, from a payload staged by
  `tools/packaging/windows/stage.py`. Restage after changing the core or the DLL.
- The full engine host stays gated and refuses by design (`WindowsHost.screen`, `input`, guards,
  `runtime.axtree.make_reader`). These are readiness gates, not bugs: do not remove a refusal.
- Real input needs both a `desktop-input` DLL build and `AIRFLOW_ENABLE_SENDINPUT=1`. The optional
  UI-TARS cloud fallback is described in `documentation/WINDOWS_UI_TARS.md`.
- Status and readiness gates: `documentation/WINDOWS_CORE.md`, `clients/windows/app/README.md`,
  `clients/windows/native/README.md`.
- AGENTS.md rule 1 covers this Windows machine too. Do not launch the client,
  `tools/scripts/windows_agent_check.ps1` (without `-DryRun`) or the live `tools/scripts/windows_*`
  diagnostics: they read the desktop, hook the keyboard, record or send input. Hand the command to
  the user instead.
- `.github/workflows/windows-actions.yml` is this branch's gate and lists the Windows test files to
  run on push.
