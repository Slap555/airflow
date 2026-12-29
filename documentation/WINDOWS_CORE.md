# Windows core: P0 readiness

Windows desktop execution remains unsupported. This increment fixes the Rust wire contract, registers
a diagnostic Windows host and adds the local CPU selector path. DirectML and CUDA acceleration are
deferred to P2. Neither the application nor the desktop automation is ready for release.

## Environment

Use native Windows 10/11 x64, Python 3.12 and `uv`. The existing locked `full` dependency group
already includes torch, transformers and torchvision. No change to `pyproject.toml` or `uv.lock`
is needed and no package is installed outside that lock. Future Windows-specific dependencies
require a separate proposed dependency change before being added.

From the repository root in PowerShell:

```powershell
uv sync --locked --python 3.12 --group full
$Python = '.\.venv\Scripts\python.exe'
$env:AIRFLOW_MODELS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
```

Copy the already acquired packs to `models\selector` and `models\prefilter`, or provide their
absolute folders. Do not substitute a remote base model. Model files and the lock of model hashes
are unchanged. `runtime.weights.load_configured` reads the affine config and delegates tensor
restoration to the already existing `runtime.weights.load` and `runtime/tensorpack/`.
`action/torchmodels.py` builds the corresponding Transformers architecture and uses a strict
state dict load. A Qwen pack that declares tied embeddings may omit its redundant output head;
other missing or mismatched parameters are errors. Both tokenizers load from local files only.

Windows `action.make("auto")` chooses the torch selector when the trained pack is installed.
Explicit `AIRFLOW_BRAIN=torch` requires that pack; an automatic start without trained weights
remains rules-only. MLX remains the macOS automatic backend. The CPU selector uses the original
prompt, prefilter shortlist and shared action validation, and a fresh KV cache per prompt. An
unterminated generation at the token limit becomes a wait. The CPU path restores weights to
float32, so it needs substantially more RAM than the on-disk packed weights.

## Host safety

`runtime.host._make("win32")` creates a `WindowsHost`. Its local file adapter and
`native_version()` diagnostic are usable; its native DLL path is absolute and interpreter-relative.
The default bridge can report verified focus metadata, foreground and caller token
security, a bounded redacted UIA tree and monitor geometry, and the separate stop observer via
`WindowsHost.diagnostics`. Native input is disabled by default and the default Python bridge refuses
every input operation. An explicitly built and explicitly armed Notepad-only test session is
available for supervised keyboard and limited pointer checks. Screen and input capabilities still raise permission errors; the native Escape watcher is integrated but the missing takeover guard
keeps engine guards unhealthy and keep secure input active. Other unsupported desktop capabilities also refuse
access. `runtime.axtree.make_reader` refuses before constructing a Mac reader on Windows. These
deliberate refusals are temporary readiness gates, not a mock implementation or permission grants.

The stop gesture uses the same 450 ms maximum interval between distinct Escape presses as
macOS (`runtime/stop.py`, `runtime/host/mac.py`). The boundary is inclusive; a longer
interval must not stop the observer. Keep this shared timing policy until a deliberate
cross-platform decision changes it, and continue to exclude injected events and auto-repeat.
A live test must demonstrate an accepted double Escape and a subsequent input refusal before
the stop readiness gate can pass.

See [the native bridge diagnostic](../clients/windows/native/README.md#manual-python-diagnostic-windows-1011)
for the manual non-elevated focus and physical double Escape check.

## Offline verification

```powershell
& $Python -m pytest -q tests/inference/test_torch_selector.py tests/inference/test_packed_prefilter.py tests/inference/test_windows_weights.py tests/host/test_windows_host.py tests/host/test_windows_bridge.py tests/protocol/test_host_contract.py
& $Python tools/scripts/windows_prefilter.py .\models\prefilter
& $Python tools/scripts/windows_selector.py .\models\selector .\models\prefilter
cargo test --locked --manifest-path clients/windows/wire/Cargo.toml
```

The two inference smokes require the actual local weight packs and installed locked full group.
The selector smoke uses a synthetic snapshot and never drives an application. In the Rust
wire crate, shared fixtures are round-tripped, the declared record set is compared to the
schema, and malformed spending and failure fields are rejected.

## Outstanding readiness gates

The maintainer's physical standard-user Windows validation on `c702f48` passed
UIA, elevated-process and password refusals, physical double Escape with the
450 ms limit, opted-in keyboard, and single-monitor pointer tests at 100%,
125% and 150%. At 125% and 150% both measured cursor positions matched exactly.
Mixed-DPI and negative-origin multimonitor validation remains pending until a
second physical monitor is available. This does not enable the engine host.
See the [Windows diagnostic client](../clients/windows/app/README.md).

- Run Rust tests with the crate's required toolchain and confirm CPU inference against the actual
  packs on Windows 10/11; no model download or hardware execution occurs in the fake tests.
- Verify mixed-DPI multimonitor pointer tests on a standard-user Windows 10/11 desktop.
  Implement and verify the remaining full ScreenReader,
  Input and takeover hooks using the already declared Rust Windows API dependencies. Do not remove the desktop refusal before
  every guard and native capability passes the [porting gate](PORTING.md).
- Port speech recognition and other remaining host capabilities. Keep DirectML deferred until
  the CPU path and the native safety gates are verified.
