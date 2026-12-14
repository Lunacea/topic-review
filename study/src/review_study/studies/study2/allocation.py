"""質問の割り付け．実際の回答の受付と規模の試算が共有する純粋な規則．"""

from __future__ import annotations

import random
from typing import Any


def select(
    by_method: dict[str, list[tuple[dict[str, Any], set[str]]]],
    load: dict[str, int],
    limit: int,
    rng: random.Random,
) -> list[tuple[dict[str, Any], set[str]]]:
    for pairs in by_method.values():
        rng.shuffle(pairs)
        pairs.sort(key=lambda pair: load.get(pair[0]["id"], 0))
    methods = sorted(by_method)
    rng.shuffle(methods)
    chosen = []
    keys_of: dict[str, set[str]] = {method: set() for method in methods}
    while len(chosen) < limit:
        progressed = False
        for method in methods:
            if len(chosen) >= limit:
                break
            others = set().union(
                *(keys_of[other] for other in methods if other != method)
            )
            pairs = by_method[method]
            index = next(
                (i for i, (_, keys) in enumerate(pairs) if not keys & others), None
            )
            if index is None:
                pairs.clear()
                continue
            request, keys = pairs.pop(index)
            chosen.append((request, keys))
            keys_of[method] |= keys
            progressed = True
        if not progressed:
            break
    return chosen
