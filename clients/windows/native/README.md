# Airflow native bridge: guarded foreground keyboard

This increment adds Windows-only operations to the existing version 1 C ABI.
It does not enable Windows desktop execution in the Python host, add packages,
or change the core/client wire protocol. All operations reject with nonzero
status if they cannot complete; a rejected text operation may have inserted a
prefix before the rejection. Never retry a failed delivery automatically.

| Operation | JSON request | Successful reply |
| --- | --- | --- |
| `system.version` | `{}` | `1` |
| `screen.focused` | `{}` | `{"target":{"hwnd":1,"focus_hwnd":2,"pid":3,"runtime_id":[4,5]},"control_type":50004}` (example identities only) |
| `guard.start` | `{}` | A positive generation number |
| `guard.status` | `{}` | `{"generation":null,"installed":false,"heartbeat_recent":false,"stopped":true,"armed":false}` when idle |
| `guard.stop` | `{}` | `true` after joining the worker and draining keyboard delivery |
| `input.key` | `{"generation":1,"target":{...},"key":"enter"}` | `true` |
| `input.text` | `{"generation":1,"target":{...},"text":"Hello"}` | `true` |

A caller must use the exact target from a successful fresh `screen.focused`
read, and the generation from an explicitly started guard. Target identity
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
  generation. A failed install, stale pump heartbeat or detected desktop
  change also refuses input. Explicit stop and a new start are required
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
