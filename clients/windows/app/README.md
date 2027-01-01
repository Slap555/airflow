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
program paths, URLs or desktop input. Its explicit Start and Stop commands
control a continuous voice session. The separate interactive text window sends
only a bounded protocol v1 `say` turn in active Actions mode. The WindowsHost
engine refusal, default native input flag and stop guards are unchanged.
Connecting does not start voice, the native hook or a model download.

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
validation awaits a second physical display. The trained Qwen CPU selector and
prefilter benchmark passed on real Windows at `a1ac52d`; physical voice-to-overlay
validation remains a separate required check.
The full engine host readiness gate, capture, hotkeys, and installer are not enabled
in this scaffold. DirectML remains deferred.

### Offline CPU selector benchmark

Run these commands in non-elevated PowerShell at the repository root. The
`full` group already pins the CPU inference dependencies in `uv.lock`.
The release index identifies the trained packs, not public base models.
Only the selector and prefilter are needed (about 603 MB compressed).
If both verified packs are already in the checkout's `models/`, use that
folder instead of downloading.

```powershell
uv sync --locked --group full --python 3.12
if ($LASTEXITCODE -ne 0) { throw 'Dependency sync failed' }
$Python = (Resolve-Path .venv/Scripts/python.exe).Path
$Root = Join-Path $env:LOCALAPPDATA 'Airflow'
$Models = Join-Path $Root 'models'
$Archives = Join-Path $Root 'model-archives'
New-Item -ItemType Directory -Force -Path $Archives | Out-Null
$Index = Join-Path $Archives 'cpu.release.json'
$Release = Get-Content data/models.release.json -Raw | ConvertFrom-Json
$Release.items = @($Release.items | Where-Object { $_.id -in 'models/selector','models/prefilter' })
[IO.File]::WriteAllText($Index, ($Release | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
foreach ($Pack in $Release.items) {
    $Folder = Join-Path $Root $Pack.unpack_to
    if ((Test-Path -LiteralPath $Folder -PathType Container) -and
        (Get-ChildItem -LiteralPath $Folder -Force | Select-Object -First 1)) { continue }
    $Archive = Join-Path $Archives (([Uri]$Pack.url).Segments[-1])
    if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) {
        Invoke-WebRequest -UseBasicParsing -Uri $Pack.url -OutFile "$Archive.part" -ErrorAction Stop
        Move-Item -LiteralPath "$Archive.part" -Destination $Archive -ErrorAction Stop
    }
}
& $Python tools/packaging/install_models.py --index $Index --root $Root --archives $Archives
if ($LASTEXITCODE -ne 0) { throw 'Pack verification or installation failed' }
```

If an existing archive or pack fails verification, move the invalid files
aside before retrying; the installer never overwrites a non-empty local pack.
Set offline flags and measure on eight CPU threads, with the client closed:

```powershell
$env:AIRFLOW_MODELS = $Models
$env:AIRFLOW_CLOUD = '0'
$env:AIRFLOW_MODELS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
New-Item -ItemType Directory -Force benchmark/out | Out-Null
& $Python -m benchmark.selector_parity --models $Models --backend cpu --threads 8 --repeats 1 |
    Out-File -Encoding utf8 benchmark/out/selector-cpu.json
if ($LASTEXITCODE -ne 0) { throw 'CPU benchmark failed' }
Get-Content benchmark/out/selector-cpu.json
```

The benchmark verifies all locked files before loading, uses the existing
48- and 160-button bilingual synthetic screens, and records 24 decisions
plus two initial calls. It reports model load and label-priming times,
p50/p95 decision, first-token and prefilter latency, per-language accuracy
against expected targets, abstentions and checked action lines. It never
executes a plan, opens a window, or calls a provider. For exact cross-backend
action parity, generate a reference on Apple Silicon with the same revision
and packs:

```sh
.venv/bin/python -m benchmark.selector_parity --models models --backend mlx --repeats 1 > selector-mlx.json
```

Then add `--reference selector-mlx.json` to the Windows benchmark command.
The reference must match the locked files and workload. Without it, the
reported correctness is fixture agreement, not measured CPU/MLX parity.
Use separate processes to compare thread counts; the FP32 restored weights
use more RAM than the compressed packs, especially during loading.

### Tray lifecycle

Closing the settings window hides it instead of disconnecting the core. Use the
Airflow notification-area icon to reopen or hide settings. The disabled status
menu item reports the current verified connection phase, even with settings
hidden. Select **Exit Airflow** to send quit, release the child transport and exit.

While an Actions session is active, choose **Type to Airflow** from the tray to
open a small interactive window. Enter one short question or action and press
**Send**; the window hides before the core reads the target screen, and the
answer appears in the passive overlay. **Stop** ends the session. Text is not
stored in the client status or printed to its console. The overlay remains
click-through. Desktop clicks, dictation and opening apps require the explicit
native input build and `AIRFLOW_ENABLE_SENDINPUT=1` opt-in.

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


### Voice-to-overlay preview

Install the local speech model using [the pinned Whisper download and offline
instructions](../../../documentation/WINDOWS_CORE.md#local-voice-preview).
Rebuild the app and restage the runtime from this revision, using a new empty
payload folder (for example `dist/windows-payload-voice`). The staged runtime
uses the same AIRFLOW_MODELS location as the benchmark.

Connect core, choose English or Spanish, and open a normal non-elevated app
with named visible controls (for example Calculator). Use **Screen > Start
local voice preview** or **Voice preview (local)** in the tray. Settings hides
before listening. When the overlay prompts, switch to the target window and
keep focus there. Speak one instruction naming a visible button, such as
"Press the Plus button" if the button is named Plus. Wait for the inference
result. A supported selection shows the ring and suggestion for eight seconds;
the button must not be pressed and the application state must not change.

Repeat with no speech, a changed foreground window, an elevated window or a
password field, and double Escape during capture or inference. No result ring
should appear for a refused or cancelled preview. Verify that tray **Cancel
voice preview** also cancels, and that the next explicit preview can start after
the worker finishes. No microphone capture should occur just from connecting.
The six-second recording window is fixed for this first implementation.
Measure first load, STT and subsequent voice-to-overlay latency separately from
the existing selector benchmark. This is a manual, single-monitor test, not a
test of automatic desktop input.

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

### Voice feedback

An exact, unique, enabled UIA number or arithmetic button can take the local
button route before Qwen. The native action guards and desktop-input opt-in
still apply. Ambiguous names and other commands continue through the selector.
The `local_button` benchmark measures routing only; it excludes speech,
accessibility reads, overlay presentation and native action delivery.
Qwen is loaded on the first turn that needs the selector, then retained for
later turns in the same session. Exact buttons do not wait for its initial load.

The existing Screen card keeps the latest read-only voice result until the
next explicit preview. A nonactivating, click-through status bubble uses
the original Airflow typography, warm ink and waveform dimensions while
settings is hidden. The compact status bubble sits near the top of the display.
Listening ends after a short silence, with a 30-second
safety limit; the bubble shows loading, processing, success,
cancellation or a localized error. The terminal bubble is timed, while
the settings card retains the result. Stops from the physical observer
are distinguished from the Cancel button; unreadable tokens, missing
devices, model failures and lost guard health are not reported as Escape.
Only fixed reason codes cross the status boundary; no exception messages,
UIA labels or raw transcription are exposed in the feedback.

### Optional cloud speech recognition

The Screen panel offers Actions and Dictation. The global Ctrl+Alt+Space
shortcut starts the selected mode. Dictation bypasses the selector and sends
bounded Unicode text only to a freshly verified foreground text control. It
requires a native `desktop-input` build and `AIRFLOW_ENABLE_SENDINPUT=1` in
the core environment. It refuses unknown focus, restricted tokens, password
controls and a stopped Escape generation. Actions keeps its existing behavior.

Whisper can read personal terms from `%LOCALAPPDATA%\Airflow\vocabulary.json`
(next to the `models` directory). Create an editable JSON array such as
`["Calculadora", "siete", "Bloc de notas"]`. Airflow validates its size and
uses the terms as an initial transcription prompt; it does not send this file
to Deepgram or add it to the payload. Changes apply on the next utterance.

Whisper remains the default and works offline. An explicit cloud voice choice
streams live microphone chunks to Deepgram Nova-3 while listening. The provider
confirms a turn after a 500 ms endpointing pause, with a 1000 ms utterance-end
fallback. A continuous Airflow session opens a new stream for the next turn.
The selector and screen reads remain local. Audio stays in memory and the
request opts out of model improvement. Airflow does not save audio or transcripts.

For a local development session, keep only `DEEPGRAM_API_KEY=<your key>` in a
root `.env`; Git already ignores it. After staging the current core and building
the Windows app, set `AIRFLOW_WINDOWS_PAYLOAD` and `AIRFLOW_MODELS` as above,
then launch from a normal PowerShell session:

```powershell
Remove-Item Env:AIRFLOW_CLOUD -ErrorAction SilentlyContinue
& .\tools\scripts\windows_deepgram.ps1
```

The launcher loads the one allowed key into its process, selects Deepgram,
and removes both variables when the app exits. `AIRFLOW_CLOUD=off` rejects
cloud voice. Do not paste a credential into a command, log, or tracked file.
The app's staged Python child receives the selected voice setting for this
explicit session; the local `.env` is not copied into the payload.
