from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from action.torch_encoder import TorchEncoder

TEXTS = ["save the document", "guardar el documento", "open settings", "abrir configuración"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check CPU prefilter inference using only a local model pack")
    parser.add_argument("folder", type=Path, help="Local prefilter pack containing config and weights")
    arguments = parser.parse_args()
    encoder = TorchEncoder(str(arguments.folder.resolve()), "cpu", local_only=True)
    embeddings = encoder.embed(TEXTS, "query: ")
    if embeddings.shape != (len(TEXTS), 384) or not np.isfinite(embeddings).all():
        print("Invalid embedding shape or values", file=sys.stderr)
        return 1
    if not np.allclose(np.linalg.norm(embeddings, axis=1), 1.0, atol=1e-5):
        print("Embeddings are not normalized", file=sys.stderr)
        return 1
    print(f"Prefilter OK: {encoder.device}; {embeddings.shape[0]} x {embeddings.shape[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
