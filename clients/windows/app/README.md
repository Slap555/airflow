# Airflow for Windows: settings client

This is the first Tauri 2 desktop client, not a desktop-execution release.
It uses React and TypeScript for the local WebView, and the existing Rust
`airflow-wire` and `airflow-transport` crates for the core connection.

The Connect button starts the existing staged Python core through the transport.
The core receives a version 1 `hello`, and the client waits up to 20 seconds for
a validated `ready` record. It displays the actual core version, preferences,
languages, provider availability and permission reports. Unknown message types
are skipped; malformed known records, version mismatches, failures, and EOF
clear the ready state. Disconnect sends `quit` and shuts down the transport.
Closing the settings window hides it; the transport owns the child job object.

The main window is granted only named IPC operations for connection, permission
reports, settings and providers. It cannot send raw wire records or choose
program paths, URLs or desktop input. It does not send start or say. The
WindowsHost engine refusal, default native input flag and stop guards are unchanged.
No voice, native hook or model download is started by this client.

Settings writes use protocol v1 changes, with confirmation from the core, not
optimistic updates. The read-only conversation_failed flag is never written.
The child requires explicit account choice; a stored key alone cannot turn cloud
on. Selecting an account preserves the current cloud policy. Cloud discovery is
blocked offline, and listing models requires an explicit confirmation even for
local providers. Keys are written to the current user's Windows Credential
Manager as Airflow/<registry key name>; they are never returned over IPC.
The UI clears the password control before sending the one-time key request.

## Build on Windows 10/11 x64

Use non-elevated PowerShell, the Microsoft C++ build tools and Windows SDK,
WebView2 Runtime, Rust 1.100 or newer, and Node.js 22.12 or newer. The separate
app manifests and lockfiles do not change the Python dependency groups.

From the repository root:

```powershell
Push-Location clients/windows/app
npm ci
npm run build
cargo test --locked --manifest-path src-tauri/Cargo.toml --features custom-protocol
cargo build --locked --manifest-path src-tauri/Cargo.toml --features custom-protocol
Pop-Location
```

The executable is
`clients/windows/app/src-tauri/target/debug/airflow-windows.exe`.
The frontend is embedded from the built `dist` directory; there is no HTTP
server or installer in this increment.

## Connect to the real core

Use a trusted staged runtime. The client accepts only the absolute payload path supplied at process startup
in `AIRFLOW_WINDOWS_PAYLOAD`, not a path supplied by a WebView. Use the existing
[staging tool](../../../tools/packaging/windows/stage.py) to prepare the payload,
with a default (no desktop-input feature) native DLL and a uv-managed
standalone CPython 3.12 interpreter. The staging tool installs the existing
locked full group; it does not fetch the model weights.

For example, from the repo root and with a previously installed uv-managed Python:

```powershell
cargo build --locked --manifest-path clients/windows/native/Cargo.toml
$ManagedPython = (uv python find --managed-python --system --no-project --no-python-downloads 3.12).Trim()
$Native = (Resolve-Path clients/windows/native/target/debug/airflow_native.dll).Path
$Payload = Join-Path $PWD 'dist/windows-payload'
python.exe -m tools.packaging.windows.stage --python $ManagedPython --native $Native --out $Payload --verify
```

If `uv python find` returns a junction or other reparse-point alias, the staging
tool intentionally rejects it. Resolve the actual interpreter before staging:

```powershell
$ManagedPython = (python.exe -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' $ManagedPython).Trim()
```

If that still points to a junction, use the actual uv-managed CPython 3.12
installation folder and its `python.exe`; do not bypass the reparse-point checks.

The output folder must be absent or empty. Restage from this revision: the
settings client uses the Windows credential backend in the updated Python core.
Use a new output path if an older payload already exists. Then launch with the model tools
in offline mode:

```powershell
$env:AIRFLOW_WINDOWS_PAYLOAD = (Resolve-Path $Payload).Path
$env:AIRFLOW_CLOUD = 'off'
$env:AIRFLOW_MODELS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& .\clients\windows\app\src-tauri\target\debug\airflow-windows.exe
```

Explicitly select Connect core and wait for the validated ready state.
Check permissions should show the actual WindowsHost report (unknown is
expected for unfinished capabilities). Select Disconnect and confirm the
preferences and provider list disappear. Connect again, then close the
window and reopen it from the tray to verify the same core is still connected. A wrong or missing path must never show
Connected. These are manual client checks, not automated UI tests.

## Scope remaining

The single-monitor native P0 checks passed on real standard-user Windows,
including 125% and 150% with zero physical-pixel error. Mixed-DPI multimonitor
validation awaits a second physical display. Actual CPU inference with the
trained Qwen selector and prefilter packs is still a separate required check.
The full engine host readiness gate, capture, hotkeys, and installer are not enabled
in this scaffold. DirectML remains deferred.

### Tray lifecycle

Closing the settings window hides it instead of disconnecting the core. Use the
Airflow notification-area icon to reopen or hide settings. The disabled status
menu item reports the current verified connection phase, even with settings
hidden. Select **Exit Airflow** to send quit, release the child transport and exit.

### Overlay preview

Open **Screen** and select **Preview overlay** in settings, even without connecting a core. A timed
orange ring and dark note appear on the primary display; **Clear** removes
both local and protocol marks. The overlay can read only its renderable marks,
never connection, setting or key commands. The core's ring, draw, note and clear
events share the same renderer. A primary-monitor physical window is placed
in Per-Monitor V2 context; logical protocol points are normalized once using
its actual DPI. Marks outside the primary display are refused until mixed-DPI
multimonitor validation is complete. Failed click-through style or DPI checks
hide the overlay. Capture exclusion is requested and checked when available;
Windows does not guarantee exclusion from every capture API.


### Shared visual design

Settings follows the 1080 x 716 point window, 236 point sidebar, 50 point
rows, 14 point cards and Figtree typography of AirflowUI. The existing
font, app icon, provider artwork and their resource licenses are bundled directly from
clients/macos/Resources by Vite, without copying or modifying the source.
The SVG paths are the 26 original 24 point vectors in Icons/Icon.swift.
English and Spanish settings labels follow CopyTranslations.swift and
the relevant settings views; Windows-only disclosures identify unavailable
engine capabilities. Only implemented settings pages are shown. The
overlay uses the original orange rounded ring, 1.5 point stroke, halo and
13.5 point semibold dark labels. No simulated live conversation or
confirmation UI is introduced.
