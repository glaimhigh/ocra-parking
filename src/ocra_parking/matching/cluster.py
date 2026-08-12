"""Union-find clustering with one-per-provider validation."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from rapidfuzz import fuzz

from ocra_parking.models import MatchGroup, PairScore
from ocra_parking.normalize.text import canonicalize_name


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}
        self.rank: dict[int, int] = {}

    def add(self, x: int) -> None:
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0

    def find(self, x: int) -> int:
        self.add(x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            self.parent[ra] = rb
        elif self.rank[ra] > self.rank[rb]:
            self.parent[rb] = ra
        else:
            self.parent[rb] = ra
            self.rank[ra] += 1

    def components(self) -> dict[int, list[int]]:
        groups: dict[int, list[int]] = defaultdict(list)
        for x in self.parent:
            groups[self.find(x)].append(x)
        return dict(groups)


def cluster_matches(
    facilities: list[dict[str, Any]],
    pairs: list[PairScore],
) -> list[MatchGroup]:
    """
    Cluster accepted match pairs. Enforce at most one facility per provider
    per group; on collision keep the highest-scoring member and flag siblings.
    """
    by_id = {int(f["id"]): f for f in facilities}
    edge_score: dict[tuple[int, int], float] = {}
    uf = UnionFind()

    for pair in pairs:
        if pair.decision != "match":
            continue
        a, b = pair.a_facility_id, pair.b_facility_id
        uf.union(a, b)
        key = tuple(sorted((a, b)))
        edge_score[key] = max(edge_score.get(key, 0.0), pair.total_score)

    groups: list[MatchGroup] = []
    for _root, members in uf.components().items():
        if len(members) < 2:
            continue
        airport = by_id[members[0]]["airport"]
        by_provider: dict[str, list[int]] = defaultdict(list)
        for mid in members:
            by_provider[by_id[mid]["provider"]].append(mid)

        flags: list[str] = []
        kept: list[int] = []
        for provider, ids in by_provider.items():
            if len(ids) == 1:
                kept.append(ids[0])
                continue

            other_provider_ids = [
                mid for mid in members if by_id[mid]["provider"] != provider
            ]

            def strength(fid: int) -> tuple[float, float, float]:
                cross = [
                    edge_score.get(tuple(sorted((fid, other))), 0.0)
                    for other in other_provider_ids
                ]
                cross_best = max(cross, default=0.0)
                cross_sum = sum(cross)
                name_a = canonicalize_name(by_id[fid].get("name") or "", airport)
                name_sims = []
                for other in other_provider_ids:
                    name_b = canonicalize_name(by_id[other].get("name") or "", airport)
                    if name_a and name_b:
                        # token_set_ratio alone treats "top spots in quikpark" as a
                        # perfect match to "quikpark"; blend with plain ratio.
                        set_r = fuzz.token_set_ratio(name_a, name_b) / 100.0
                        plain = fuzz.ratio(name_a, name_b) / 100.0
                        name_sims.append(0.5 * set_r + 0.5 * plain)
                name_best = max(name_sims, default=0.0)
                # Prefer name alignment first so "QuikPark LAX" wins over a
                # slightly closer geo neighbor like "Top Spots in QuikPark".
                return (name_best, cross_best, cross_sum)

            ranked = sorted(ids, key=strength, reverse=True)
            kept.append(ranked[0])
            flags.append(
                f"provider_collision:{provider}:kept={ranked[0]}:siblings={ranked[1:]}"
            )

        if len(kept) < 2:
            continue

        edge_vals: list[float] = []
        for i in range(len(kept)):
            for j in range(i + 1, len(kept)):
                key = tuple(sorted((kept[i], kept[j])))
                if key in edge_score:
                    edge_vals.append(edge_score[key])
        confidence = sum(edge_vals) / len(edge_vals) if edge_vals else 0.0

        groups.append(
            MatchGroup(
                airport=airport,
                confidence=round(confidence, 4),
                member_facility_ids=sorted(kept),
                flags=flags,
            )
        )

    groups.sort(key=lambda g: (g.airport, -g.confidence))
    return groups
