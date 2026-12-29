from __future__ import annotations

from collections.abc import Collection

from .limits import BIASES_SUFFIX, SCALES_SUFFIX, WEIGHT_SUFFIX


def resolve_affine_keys(weight: str, names: Collection[str]) -> tuple[str, str] | None:
    """Resolve one complete affine metadata pair in either supported naming layout."""
    bases = (weight, weight.removesuffix(WEIGHT_SUFFIX)) if weight.endswith(WEIGHT_SUFFIX) else (weight,)
    present = [base for base in bases if base + SCALES_SUFFIX in names or base + BIASES_SUFFIX in names]
    if not present:
        return None
    if len(present) != 1:
        raise ValueError(f"{weight} has ambiguous affine metadata layouts")

    base = present[0]
    other_weight = base if base != weight else base + WEIGHT_SUFFIX
    if other_weight in names:
        raise ValueError(f"{weight} shares affine metadata with {other_weight}")

    scales, biases = base + SCALES_SUFFIX, base + BIASES_SUFFIX
    if scales not in names:
        raise ValueError(f"{weight} has biases but no scales")
    if biases not in names:
        raise ValueError(f"{weight} has scales but no biases")

    return scales, biases
