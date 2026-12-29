# Airflow native bridge: Windows diagnostics

This increment adds Windows-only operations to the existing version 1 C ABI.
It does not enable Windows desktop execution in the Python host, add packages,
or change the core/client wire protocol. All operations reject with nonzero
status if they cannot complete; a rejected text operation may have inserted a
prefix before the rejection. Never retry a failed delivery automatically.

| Operation | JSON request | Successful reply |
| --- | --- | --- |
| `system.version` | `{}` | `1` |
| `system.input_enabled` | `{}` | `false` in a default build |
| `screen.focused` | `{}` | `{"target":{"hwnd":1,"focus_hwnd":2,"pid":3,"runtime_id":[4,5]},"control_type":50004}` (example identities only) |
| `screen.tree` | `{}` | Verified foreground tree with physical bounds, parent indices, runtime IDs, safe labels and redacted branch count |
| `screen.geometry` | `{}` | Focus target, physical monitor, virtual desktop and focus rectangles, monitor scale percent |
| `guard.start_test` | `{"enable_input":true,"target":{...}}` | Generation bound to verified Notepad edit/document focus; off in default DLL |
| `guard.stop_owned` | `{"generation":1}` | `true` after releasing precisely that generation |
| `input.mouse` (disabled by default) | `{"generation":1,"geometry":{...},"x":10,"y":20,"action":"move"}` | `true` for move or `left_click` |
| `security.foreground` | `{}` | Foreground HWND, caller and target PID, elevation, UIAccess, integrity RID, and `passes_token_check` |
| `guard.start_diagnostic` | `{}` | Listen-only Escape diagnostic generation, default DLL only |
| `guard.escape_diagnostics` | `{"generation":1}` | Escape-only aggregate counters, intervals and observer/thread state for that generation |
| `guard.start` | `{}` | A positive generation number |
| `guard.status` | `{}` | `{"generation":null,"installed":false,"heartbeat_recent":false,"stopped":true,"escape_detected":false,"armed":false}` when idle |
| `guard.stop` | `{}` | `true` after joining the worker and draining keyboard delivery |
| `input.key` (disabled by default) | `{"generation":1,"target":{...},"key":"enter"}` | `true` |
| `input.text` (disabled by default) | `{"generation":1,"target":{...},"text":"Hello"}` | `true` |

For diagnostics, Python exposes `WindowsHost.diagnostics` only. Engine
`screen`, `input` and other desktop capabilities remain refused, and engine
guards remain unhealthy. A successful `security.foreground` result reports
token metadata only; it is not an authorization to read password fields or
act. If token information is unavailable, the operation refuses to report it.
The token check is the same one used by the guarded native read.

The gated input code requires the exact target from a successful fresh
`screen.focused` read, and the generation from an explicitly started Notepad-only test guard. The read-only observer never arms input. Target identity
includes the foreground and native focused HWNDs, PID and UIA runtime ID.
The read returns metadata only: no UIA name, value, text or credential contents.
Control type is the native UIA control type ID, not a normalized engine role.

## Safety boundary

- Read and delivery refuse elevated, high-integrity and UIAccess processes,
  unknown token security, a target of higher integrity than the caller,
  an unverified input desktop, and foreground/focus mismatch.
- UIA must positively report a supported Boolean IsPassword property of false
  on the focused element and its ancestors through the foreground window.
  Native Edit/RichEdit password styles are refused independently. Missing,
  stale or cross-process UIA data is rejected instead of guessing.
- The keyboard supports only enter, tab, backspace, delete, left, right, up, down,
  home, end, space, and Unicode text (1 to 256 scalars, no control characters).
  No raw virtual keys, modifier combinations or background input.
  Each scalar or key is emitted as a bounded batch of down/up events only
  after rereading the target. Held modifiers, target changes, stop and partial
  SendInput delivery reject the remainder and latch the session.
- The tree walks foreground raw UIA children, omits protected or cross-process
  subtrees, never reads Value/Text patterns or editable/document/text names, and
  refuses incomplete results due to depth/node caps or changed focus. Labels from
  other controls may contain personal data; diagnostics are local and the script
  prints counts rather than names.
- Pointer tests use Per-Monitor V2 on the calling thread, restored afterward.
  Coordinates are logical offsets from the explicit physical monitor origin,
  not global DIPs. The exact monitor, virtual desktop, scaling, focused control
  bounds and UIA hit are rechecked. Only move and left click within the exact
  focused control are allowed; cross-monitor controls, drag and scrolling are
  excluded from this increment.
- A low-level keyboard hook on its own message-pump thread observes two
  distinct physical Escape presses within 450 ms. It ignores injected events
  and auto-repeat, forwards all events, and latches stop permanently for that
  generation. Only a double physical Escape sets `escape_detected`; a failed
  install, stale pump heartbeat or detected desktop change also latches stop
  but never sets that field. Explicit stop and a new start are required
  before a new generation. Call stop and wait for it before unloading the DLL.

This is not the host readiness gate. A recent heartbeat only demonstrates a
recently active pump and successful initial hook registration: Windows may
silently remove a low-level hook. UIA properties depend on providers, COM
calls may block, and SendInput targets the foreground input stream rather than
a specific HWND. Rechecks reduce but cannot eliminate the race between a
focus/security change and OS delivery. A partial batch cannot be rolled back.
A successful call does not prove the app acted on it.

Keep Python desktop execution disabled until actual Windows verification,
including hook failure, credentials, UAC and focus changes, and the remaining
porting gate in `documentation/PORTING.md`. No live desktop test is part of
the automated suite.

## Verify from PowerShell

Use an installed Rust toolchain meeting the manifests' Rust 1.100 minimum
and the Windows MSVC linker/SDK, in a non-elevated PowerShell from the repo root.

```powershell
cargo --version
rustc --version

cargo build --locked --manifest-path clients/windows/native/Cargo.toml
cargo test --locked --manifest-path clients/windows/native/Cargo.toml
cargo test --locked --manifest-path clients/windows/wire/Cargo.toml --test fixtures
cargo test --locked --manifest-path clients/windows/wire/Cargo.toml
```

The native unit tests exercise pure policy, event construction and closed
dispatch using fakes or local data. They do not install hooks, read the desktop
or call SendInput. The wire fixture target checks the shared schema and
messages in `protocol/`, including record shape and round trips.


## Manual Python diagnostic (Windows 10/11)

From the repository root, without administrator privileges, build the default
DLL and use an installed Windows x64 Python 3.12 or 3.13:

```powershell
cargo build --locked --manifest-path clients/windows/native/Cargo.toml
py -3.12 tools/scripts/windows_native.py --dll .\clients\windows\native\target\debug\airflow_native.dll
```

If using the existing project virtual environment, substitute
`& .\.venv\Scripts\python.exe` for `py -3.12`. Without `--dll`, the
bridge looks only beside the interpreter as before. The manual path is
explicitly resolved to an absolute file path; it is never searched on PATH.

Open an ordinary blank text editor before starting. Switch focus to a
non-password control within five seconds. The script displays local token
metadata and UIA identity only; it never reads the control text or value.
After seeing the Escape prompt, physically press and release Escape twice
within 450 ms, before the 30-second deadline. The script distinguishes
double Escape from hook loss or timeout, releases the hook in a finally
block, and returns a nonzero status if any check fails.

An inaccessible, unsupported or changed focus is a legitimate diagnostic
refusal. Try a simple ordinary control rather than relaxing the safety
checks. No tests install a live hook or drive the desktop, and the manual
script cannot enable native input or emit any synthetic events.

## Escape-only diagnostic (manual, standard user)

To isolate a live double Escape timeout, build the default DLL and run the
dedicated listener from a non-elevated PowerShell:

```powershell
cargo build --locked --manifest-path clients/windows/native/Cargo.toml
python tools/scripts/windows_escape.py --dll .\clients\windows\native\target\debug\airflow_native.dll
```

Wait for READY, focus a blank Notepad document, then physically press and release
Escape twice within 450 ms. Repeat if necessary, within the 30-second deadline.
Only the explicitly started diagnostic observer records aggregates in memory.
The script prints changed snapshots and the final timeout snapshot, and joins
the observer before exiting. No UIA read, other keyboard event counters, raw key
events, text, absolute event timestamps, files or network telemetry are recorded.

- `counts.events_total` is the sum of Escape down/up events delivered to the hook.
- `physical` means Windows did not mark the event as injected. `injected` means
  either existing injected flag was set. These are separate streams, not proof
  of a hardware source. Each has down, up, distinct down and repeat down counts,
  plus the last and minimum interval between distinct downs (milliseconds).
- `status` preserves the existing observer generation, installation, heartbeat
  and stop flags. `hook_thread_running` reports whether the worker has finished;
  `heartbeat_age_ms` measures its last pulse. A live thread and heartbeat do not
  prove that Windows is still delivering events to the registered hook.
- No events with a live worker indicates missing callback delivery, not proof of
  its cause. Injected-only events are deliberately ineligible for stop. A physical
  repeat without a release does not count as a distinct press. A gap above 450 ms
  is outside the stop window. The stop policy and input gates are unchanged.

## Controlled Notepad tests (manual, standard user)

Keep the default DLL separate from the explicit test DLL:

```powershell
$Native = 'clients/windows/native/Cargo.toml'
cargo build --locked --manifest-path $Native
cargo test --locked --manifest-path $Native
cargo build --locked --manifest-path $Native --features desktop-input --target-dir clients/windows/native/target-test-input
cargo test --locked --manifest-path $Native --features desktop-input --target-dir clients/windows/native/target-test-input
$Default = '.\clients\windows\native\target\debug\airflow_native.dll'
$Test = '.\clients\windows\native\target-test-input\debug\airflow_native.dll'
py -3.12 tools/scripts/windows_input.py --dll $Default
py -3.12 tools/scripts/windows_input.py --dll $Test
py -3.12 tools/scripts/windows_input.py --dll $Test --enable-input-test
py -3.12 tools/scripts/windows_input.py --dll $Test --enable-input-test --mode focus-change
py -3.12 tools/scripts/windows_input.py --dll $Test --enable-input-test --mode escape
py -3.12 tools/scripts/windows_input.py --dll $Test --enable-input-test --mode mouse
```

Use a blank unsaved document; verify the exact text only in the explicit test.
The stale-focus and Escape tests must not insert text. The mouse test is limited
to moving and clicking within the focused document. Repeat with different monitor
scales, including one to the left of the primary display. The test reports
native acceptance, not independent proof of an application effect.

For a password-control refusal, open a **second** non-elevated PowerShell
and run `powershell -NoProfile -STA -File tools/scripts/windows_password_fixture.ps1`.
In the first shell, run:

```powershell
py -3.12 tools/scripts/windows_input.py --dll $Default --mode password
```

Focus the dummy masked field within the countdown. No real credentials are
needed or read. The elevated-target rejection requires an independently existing
elevated window while the test process stays non-elevated:

```powershell
py -3.12 tools/scripts/windows_input.py --dll $Default --mode elevated
```

If no elevated window is available, leave that test unverified. Unknown tokens
also refuse any access but are not proof of an elevation-specific rejection.
These are manual checks, not CI tests. No controlled delivery goes through
WindowsHost; its engine capabilities remain gated.
