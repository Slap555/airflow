from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from action.windows_encoder import WindowsEncoder

TEXTS = ["save the document", "guardar el documento", "open settings", "abrir configuración"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check local prefilter inference without a desktop host or network")
    parser.add_argument("folder", type=Path, help="Local prefilter pack containing config and weights")
    parser.add_argument("--device", choices=("cpu", "directml", "cuda", "auto"), default="cpu")
    arguments = parser.parse_args()
    model = str(arguments.folder.resolve())
    encoder = WindowsEncoder(model, arguments.device)
    embeddings = encoder.embed(TEXTS, "query: ")
    if embeddings.shape != (len(TEXTS), 384) or not np.isfinite(embeddings).all():
        print("Invalid embedding shape or values", file=sys.stderr)
        return 1
    if not np.allclose(np.linalg.norm(embeddings, axis=1), 1.0, atol=1e-5):
        print("Embeddings are not normalized", file=sys.stderr)
        return 1
    if arguments.device in ("directml", "cuda") and encoder.device != arguments.device:
        print(f"Requested {arguments.device}; fell back to {encoder.device}", file=sys.stderr)
        return 1
    active_device = encoder.device
    if active_device != "cpu":
        reference = WindowsEncoder(model, "cpu").embed(TEXTS, "query: ")
        cosine = np.sum(reference * embeddings, axis=1)
        if not np.all(cosine >= 0.999):
            print(f"CPU parity failed: minimum cosine {cosine.min():.6f}", file=sys.stderr)
            return 1
        print(f"CPU parity: minimum cosine {cosine.min():.6f}")
    print(f"Prefilter OK: {active_device}; {embeddings.shape[0]} x {embeddings.shape[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
