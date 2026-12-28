from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from action.prefilter import Prefilter
from action.torch_selector import TorchSelector
from runtime.snapshot import Element, Snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify local CPU Qwen selection against a synthetic screen")
    parser.add_argument("selector", type=Path, help="Local merged Qwen selector pack")
    parser.add_argument("prefilter", type=Path, help="Local BERT prefilter pack")
    arguments = parser.parse_args()
    prefilter = Prefilter(str(arguments.prefilter.resolve()), local_only=True)
    selector = TorchSelector(str(arguments.selector.resolve()), prefilter=prefilter)
    screen = Snapshot({"name": "Editor"}, elements=[
        Element(1, "AXButton", "button", "Save"),
        Element(2, "AXButton", "button", "Cancel"),
    ])
    actions = list(selector.plan("en", "press Save", screen, []))
    if [(item.verb, item.target) for item in actions] != [("press", 1)]:
        print("Selector did not identify the requested synthetic control", file=sys.stderr)
        return 1
    print(f"Selector OK: CPU; {selector.last.ms_total:.1f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
