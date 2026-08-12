"""Candidate generation for facility matching."""

from __future__ import annotations

from typing import Any, Iterable

from rapidfuzz import fuzz

from ocra_parking.normalize.geo import haversine_m
from ocra_parking.normalize.text import canonicalize_name


def generate_candidates(
    facilities: list[dict[str, Any]],
    *,
    max_distance_m: float = 1000.0,
    name_gate: float = 70.0,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """
    Block by airport; only compare different providers.
    Keep pairs within max_distance_m OR with strong name similarity
    (so missing-coordinate records are not dropped).
    """
    by_airport: dict[str, list[dict[str, Any]]] = {}
    for f in facilities:
        by_airport.setdefault(f["airport"], []).append(f)

    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for airport, group in by_airport.items():
        n = len(group)
        for i in range(n):
            a = group[i]
            for j in range(i + 1, n):
                b = group[j]
                if a["provider"] == b["provider"]:
                    continue
                dist = haversine_m(a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng"))
                name_a = canonicalize_name(a.get("name") or "", airport)
                name_b = canonicalize_name(b.get("name") or "", airport)
                name_sim = fuzz.token_set_ratio(name_a, name_b) if name_a and name_b else 0.0
                if dist is not None and dist <= max_distance_m:
                    pairs.append((a, b))
                elif name_sim >= name_gate:
                    pairs.append((a, b))
    return pairs


def iter_airports(facilities: Iterable[dict[str, Any]]) -> list[str]:
    return sorted({f["airport"] for f in facilities})
