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
`screen.focused` read, and the generation from an explicitly started guard. Target identity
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
  No raw virtual keys, modifier combinations, pointer or background input.
  Each scalar or key is emitted as a bounded batch of down/up events only
  after rereading the target. Held modifiers, target changes, stop and partial
  SendInput delivery reject the remainder and latch the session.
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
