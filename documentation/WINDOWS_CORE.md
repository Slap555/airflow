# Windows core: local prefilter

This is a first Windows inference increment, not a supported Windows desktop host. The macOS
MLX encoder, selector and client are unchanged. `runtime/host/` still refuses a Windows host;
no desktop permissions, input, screen capture or cloud access are enabled by this increment.

## Requirements

Use native Windows 10/11 x64, Python 3.12 and `uv`. CPU inference uses the existing locked `full`
dependency group. DirectML acceleration requires a DirectX 12 compatible graphics adapter,
a current driver and the optional ONNX and ONNX Runtime DirectML packages. See the
[DirectML execution provider documentation](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html).

From the repository root in PowerShell:

```powershell
uv sync --locked --python 3.12 --group full
$Python = '.\.venv\Scripts\python.exe'
$env:AIRFLOW_MODELS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
```

For DirectML only, install the optional packages into this Windows virtual environment after
syncing. Do not install `onnxruntime` and `onnxruntime-directml` together; they share an import
namespace. These optional packages are not yet included in the shared lock and their exact
compatible versions must be confirmed in Windows integration testing.

```powershell
uv pip install --python $Python onnx onnxruntime-directml
```

No dependency or lockfile changes are needed on macOS. Do not run another exact `uv sync` on the
DirectML environment without reinstalling these optional packages afterwards.

## Device selection and weights

Copy the already acquired Airflow prefilter pack to `models\prefilter` (or supply its absolute
folder). Do not substitute a remote base model. A missing or malformed local pack is an error.
The torch encoder uses the existing `runtime.weights` affine unpacker, a strict BERT state dict
load and local-only tokenizer loading. The ONNX path exports the same local encoder in memory;
no model is downloaded or written, and no separate weights need to be maintained.

Windows `Prefilter` accepts `AIRFLOW_PREFILTER_DEVICE=auto|directml|cpu|cuda` (default `auto`).
`auto` tries DirectML and then CPU. `cuda` is an explicit NVIDIA alternative using torch.
DirectML sets sequential execution and disables the memory pattern as required by ONNX Runtime.
Unsupported operators may execute on CPU. If the provider fails to initialize or inference fails,
the encoder logs the failure and switches to the local torch CPU encoder. Calls are serialized
because a DirectML session does not support simultaneous `Run` calls. Explicit CPU selection
does not import ONNX Runtime. The macOS selection path is unchanged.

## Verify without controlling the desktop

```powershell
& $Python -m pytest -q tests/inference/test_windows_prefilter.py tests/inference/test_windows_weights.py tests/inference/test_torch_encoder.py tests/vision/test_windows_device.py
& $Python tools/scripts/windows_prefilter.py .\models\prefilter --device cpu
& $Python tools/scripts/windows_prefilter.py .\models\prefilter --device directml
```

The second smoke command requires local weights. The third requires DirectML and fails if it
falls back to CPU; it also compares the resulting normalized embeddings with CPU inference.
The default DirectML adapter is the primary adapter. Check which GPU is active on a multi-GPU
machine. A session listing DirectML does not imply all operators ran on the GPU. Measure real
latency and memory, especially on integrated AMD GPUs, before advertising acceleration.
In-memory export increases startup costs and is repeated after the prefilter is released.

## Remaining Windows integration

- Verify the actual released prefilter pack and ONNX export on Windows 10 and 11, including AMD
  DirectML hardware, and pin a tested optional dependency set.
- Port and verify the trained Qwen selector and speech recognition (including the packed STT
  weights). The prefilter is only a component, not a replacement for those models.
- Keep the host unsupported until the remaining native capabilities and stop, takeover and
  secure-input checks pass on Windows, as specified in [PORTING.md](PORTING.md).
