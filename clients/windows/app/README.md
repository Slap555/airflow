# Airflow for Windows: diagnostic client

This is the first Tauri 2 desktop client, not a desktop-execution release.
It uses React and TypeScript for the local WebView, and the existing Rust
`airflow-wire` and `airflow-transport` crates for the core connection.

The Connect button starts the existing staged Python core through the transport.
The core receives a version 1 `hello`, and the client waits up to 20 seconds for
a validated `ready` record. It displays the actual core version, preferences,
languages, provider availability and permission reports. Unknown message types
are skipped; malformed known records, version mismatches, failures, and EOF
clear the ready state. Disconnect sends `quit` and shuts down the transport.
Closing the window also shuts down the child; the transport owns the job object.

Only four named IPC operations are granted to the local main window. The
WebView cannot pass a program path, a shell command, raw protocol records,
credentials, URLs or desktop input requests to Rust. It may connect, query
status, check permissions, and disconnect. The UI does not send `start`,
`say`, `settings_set`, provider discovery or key commands. The WindowsHost
engine refusal, native default input flag and stop guards are unchanged.
No model, cloud service, native hook or microphone is started by this client.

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

The output folder must be absent or empty. If there is already a verified payload,
reuse its absolute path instead of restaging. Then launch with the model tools
in offline mode:

```powershell
$env:AIRFLOW_WINDOWS_PAYLOAD = (Resolve-Path $Payload).Path
$env:AIRFLOW_MODELS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& .\clients\windows\app\src-tauri\target\debug\airflow-windows.exe
```

Explicitly select Connect core and wait for the validated ready state.
Check permissions should show the actual WindowsHost report (unknown is
expected for unfinished capabilities). Select Disconnect and confirm the
preferences and provider list disappear. Connect again, then close the
window to verify clean shutdown. A wrong or missing path must never show
Connected. These are manual client checks, not automated UI tests.

## Scope remaining

The single-monitor native P0 checks passed on real standard-user Windows,
including 125% and 150% with zero physical-pixel error. Mixed-DPI multimonitor
validation awaits a second physical display. Actual CPU inference with the
trained Qwen selector and prefilter packs is still a separate required check.
The full engine host readiness gate, credential UI, provider connection,
settings writes, overlay, capture, hotkeys, tray, and installer are not enabled
in this scaffold. DirectML remains deferred.

### Tray lifecycle

Closing the settings window hides it instead of disconnecting the core. Use the
Airflow notification-area icon to reopen or hide settings. The disabled status
menu item reports the current verified connection phase, even with settings
hidden. Select **Exit Airflow** to send quit, release the child transport and exit.
