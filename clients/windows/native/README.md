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
The stale-focus and Escape tests must not insert text. Press and release Escape
twice comfortably within 450 ms; a longer interval is correctly rejected. The
ordinary mouse test reports native acceptance, not independent proof of movement.

### Physical DPI validation

Use Windows Display settings to select 125%, then 150% scaling. For each run,
put the blank Notepad document entirely inside the selected monitor. Do not move
the mouse after the countdown. These tests require the explicit input flag and
an independently measured physical cursor position via GetPhysicalCursorPos
under a verified Per-Monitor V2 thread context. Native movement converts monitor-local
DIPs to physical pixels once and uses SetPhysicalCursorPos directly, not normalized
absolute SendInput coordinates. A mismatched cursor position refuses the action.
The exact target, geometry, stop guard, and cursor position are checked again before
SendInput can deliver the paired left-button events.

```powershell
python.exe tools/scripts/windows_dpi.py --dll $Test --enable-input-test --expect-scale 125 --monitor primary
python.exe tools/scripts/windows_dpi.py --dll $Test --enable-input-test --expect-scale 150 --monitor primary
```

For mixed-DPI verification, use two physical monitors with different scales.
Move Notepad to the second monitor, then run the matching scale (150% shown).
If Windows positions the second monitor to the left or above the primary,
use the stronger negative-origin check instead:

```powershell
python.exe tools/scripts/windows_dpi.py --dll $Test --enable-input-test --expect-scale 150 --monitor secondary
python.exe tools/scripts/windows_dpi.py --dll $Test --enable-input-test --expect-scale 150 --monitor negative-origin
```

Each run refuses mismatched scale/placement, prints monitor and virtual desktop
rectangles, and measures two distinct physical cursor positions after guarded move
and left click. The tolerance is one physical pixel; a larger mismatch fails.
The test verifies cursor position and native click acceptance, not arbitrary
application effects. A single-monitor system cannot pass the secondary check.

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

Use the ordinary (non-elevated, medium-integrity) Python process for the test.
Focus a separately elevated window, such as an elevated PowerShell that the
operator opened and approved, without running commands in that window. The script
reports caller and target token metadata and requires a verified elevated,
high-integrity target, a negative token check and refusal of all three native
focus, tree and geometry reads. It does not send keyboard or mouse input to
the elevated window. If token metadata cannot be read or no elevated window
is available, the live elevation-specific test is inconclusive, not a pass.

These are manual checks, not CI tests. No controlled delivery goes through
WindowsHost; its engine capabilities remain gated.

### Read-only hosted window probe

The diagnostic focus, tree and geometry operations recognize a genuine
System32 ApplicationFrameHost with one visible, directly attached CoreWindow.
Both the frame and content process must pass the unchanged token policy.
The UIA tree is rooted at the verified content window; its target reports
the frame HWND, CoreWindow HWND and actual content PID. The native input
paths retain the original same-process checks and Notepad-only test policy.

On physical Windows, use a default DLL and run (without administrator):

```powershell
cargo build --locked --manifest-path clients/windows/native/Cargo.toml
.\.venv\Scripts\python.exe tools/scripts/windows_uia.py --dll clients/windows/native/target/debug/airflow_native.dll
```

Focus a Calculator control before the delay expires. The probe prints only
identities, counts and static native refusal reasons, not UIA names or
content. A refusal followed by a successful retry is reported as a changed
foreground, not as a diagnosis of the original failure.

### Read-only UIA architecture and diagnostic matrix

Screen observation uses a separate MTA thread for each serialized operation. COM references
are released on that thread before it joins. The read-only client prefers CUIAutomation8
and falls back to CUIAutomation if the newer class or interface is unavailable. UIA2
connection and transaction timeouts are best-effort settings of 1 second. A missing
IUIAutomation2 interface or failed timeout setter records a warning and continues with
the provider's defaults; security checks remain mandatory. Tree scanning has an 8-second
cooperative budget (focus verification has its own 4-second budget). These are not hard
wall-clock deadlines for arbitrary COM calls. The matrix script isolates each probe in a
subprocess with a 25-second watchdog; the runtime does not terminate or detach a COM thread.

The foreground HWND, its native focus HWND and all native parents must belong to the actual
foreground window. Every UIA PID and nonzero HWND is checked using the existing token policy.
Virtual elements may come from a different process if the verified raw UIA ancestry reaches
the foreground HWND root, or a separately verified hosted CoreWindow. No browser or process-name
allowlist grants access. Unknown tokens and out-of-window native handles are refused.
An explicit password flag always refuses a read. An absent or UIA NotSupported password
property is accepted only for a known non-input control role, with no native text-input
class and no writable ValuePattern. VT_UNKNOWN must match the COM identity returned by
UiaGetReservedNotSupportedValue. If pattern availability is absent, the pattern itself
must be unavailable or explicitly read-only. Unknown, custom or text-input roles and failed
editability checks remain fail-closed. Neither password values nor ValuePattern values
are read. Refused password checks include numeric control and VARIANT types when available.
The focused path is mandatory. Read-only observation does not require a provider's optional
keyboard-focus or enabled flag to agree with the authoritative focused
element; the native focus, root and focused runtime identity are checked again before return.
Input keeps the original strict same-process policy.

The tree keeps the verified focus path first, then traverses the raw children within the
existing depth/node limits. Individual branch failures are recorded and omitted, and optional
metadata failures produce conservative nonselectable or unnamed nodes. No names, values,
text patterns or password content are prefetched; the element-only metadata cache is local to
one call. A changed foreground or a failed security check on the focused path refuses the
entire snapshot. Limits produce a partial tree, not a larger unbounded request.

`screen.inspect` is an additive ABI 1 operation with a request such as
`{"operation":"tree"}`. Its reply contains exactly one of `result` or `failure`, plus up to
32 `warnings`. Failures carry a static stage and reason and, when available, HWND, PID,
depth, parent/node index, child ordinal and HRESULT. This is the report of the actual read,
not a later probe; no exception messages or control names are used for errors. Legacy
`screen.focused`, `screen.tree`, `screen.geometry` and `screen.probe` remain callable.
Restage the Python client and DLL together.

From non-elevated PowerShell in the repository root:

```powershell
cargo build --locked --manifest-path clients/windows/native/Cargo.toml
python.exe tools/scripts/windows_uia_matrix.py --dll clients/windows/native/target/debug/airflow_native.dll
```

Open Notepad, Calculator, a browser on a nonsensitive page, and Explorer when prompted.
Keep an ordinary control focused until all three reads finish. The matrix prints only IDs,
counts, durations and diagnostic codes; it does not move focus, hook the keyboard, record
audio, or enable input. Windows interactive provider compatibility must be validated on a
real PC; unit tests use no live desktop.
