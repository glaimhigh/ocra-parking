"""Weighted multi-field facility similarity scoring."""

from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz

from ocra_parking.models import PairScore
from ocra_parking.normalize.geo import geo_score, haversine_m
from ocra_parking.normalize.text import (
    canonicalize_name,
    canonicalize_street,
    extract_brand,
    extract_house_number,
    street_tokens_similar,
)

WEIGHTS = {
    "geo": 0.35,
    "name": 0.30,
    "address": 0.25,
    "brand": 0.10,
}

MATCH_THRESHOLD = 0.82
REVIEW_THRESHOLD = 0.62


def _name_score(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    airport = a.get("airport") or b.get("airport")
    na = canonicalize_name(a.get("name") or "", airport)
    nb = canonicalize_name(b.get("name") or "", airport)
    if not na or not nb:
        return None
    return fuzz.token_set_ratio(na, nb) / 100.0


def _house(facility: dict[str, Any]) -> str | None:
    return facility.get("house_number") or extract_house_number(
        facility.get("street"), facility.get("name")
    )


def _address_score(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    house_a = _house(a)
    house_b = _house(b)
    street_a = canonicalize_street(a.get("street"))
    street_b = canonicalize_street(b.get("street"))

    # If neither has street nor house, address signal is absent.
    if not house_a and not house_b and not street_a and not street_b:
        # Still try house numbers embedded only in names (already covered by _house).
        return None

    score = 0.0
    parts = 0

    if house_a and house_b:
        parts += 1
        if house_a == house_b:
            score += 1.0
        else:
            # Different house numbers on nearby lots are a strong negative.
            score += 0.0
    elif house_a or house_b:
        # One side missing house — weak/absent contribution; skip rather than invent.
        pass

    if street_a and street_b:
        parts += 1
        score += street_tokens_similar(a.get("street"), b.get("street"))
    elif not street_a and not street_b and house_a and house_b:
        # Address-less CAP lots may still share a house number extracted from name
        # (e.g. "105 Airport Parking"). Treat equal house numbers as address signal.
        parts = max(parts, 1)
        score = 1.0 if house_a == house_b else 0.0

    if parts == 0:
        return None
    return score / parts


def _brand_score(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    ba = extract_brand(a.get("name") or "") or extract_brand(a.get("operator") or "")
    bb = extract_brand(b.get("name") or "") or extract_brand(b.get("operator") or "")
    if not ba or not bb:
        return None
    return 1.0 if ba == bb else 0.0


def combine_scores(
    scores: dict[str, float | None],
    weights: dict[str, float] | None = None,
) -> float:
    """Renormalize weights over present fields and return weighted average."""
    weights = weights or WEIGHTS
    present = {k: v for k, v in scores.items() if v is not None}
    if not present:
        return 0.0
    total_w = sum(weights[k] for k in present)
    if total_w <= 0:
        return 0.0
    return sum(present[k] * (weights[k] / total_w) for k in present)


def score_pair(a: dict[str, Any], b: dict[str, Any]) -> PairScore:
    dist = haversine_m(a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng"))
    scores = {
        "geo": geo_score(dist),
        "name": _name_score(a, b),
        "address": _address_score(a, b),
        "brand": _brand_score(a, b),
    }
    reasons: list[str] = []
    if dist is not None:
        reasons.append(f"dist={dist:.0f}m")
    else:
        reasons.append("dist=unknown")

    house_a, house_b = _house(a), _house(b)
    street_a = canonicalize_street(a.get("street"))
    street_b = canonicalize_street(b.get("street"))

    # Override: same house + same street + close geo => force match
    force_match = False
    force_reject = False
    if house_a and house_b and house_a == house_b and street_a and street_b:
        if street_tokens_similar(a.get("street"), b.get("street")) >= 0.8:
            if dist is not None and dist < 150:
                force_match = True
                reasons.append("override=same_house_street_close")
            elif dist is None:
                force_match = True
                reasons.append("override=same_house_street")

    # Penalty: different house numbers on the same street
    if house_a and house_b and house_a != house_b and street_a and street_b:
        if street_tokens_similar(a.get("street"), b.get("street")) >= 0.8:
            scores["address"] = 0.0
            # Also dampen name a bit for numbered lots like 105 vs 405
            if scores["name"] is not None:
                scores["name"] = min(scores["name"], 0.4)
            reasons.append("penalty=different_house_same_street")
            if dist is not None and dist < 400:
                # Adjacent numbered lots — hard reject unless brand identical and very close
                brand = scores["brand"]
                if brand != 1.0:
                    force_reject = True
                    reasons.append("override=reject_adjacent_numbered_lots")

    # Also catch CAP-style names "105 Airport Parking" vs "405 Airport Parking"
    if house_a and house_b and house_a != house_b:
        na = canonicalize_name(a.get("name") or "", a.get("airport"))
        nb = canonicalize_name(b.get("name") or "", b.get("airport"))
        # If after removing numbers the residual names are nearly identical, reject.
        na_wo = " ".join(t for t in na.split() if t != house_a.lower())
        nb_wo = " ".join(t for t in nb.split() if t != house_b.lower())
        if na_wo and nb_wo and fuzz.token_set_ratio(na_wo, nb_wo) >= 90:
            if scores["brand"] != 1.0:
                force_reject = True
                reasons.append("override=reject_numbered_name_siblings")

    total = combine_scores(scores)

    # Require at least one identity signal (name/address/brand). Geo alone is
    # not enough — dense airport corridors produce high geo scores between
    # distinct lots, and names like "The Park at LAX" canonicalize to empty.
    identity = [
        scores[k]
        for k in ("name", "address", "brand")
        if scores[k] is not None
    ]
    strong_identity = any(v is not None and v >= 0.75 for v in identity)
    weak_only_geo = not identity or (
        max(identity) < 0.5 and (scores["geo"] or 0) >= 0.8
    )

    if force_match:
        decision = "match"
        total = max(total, MATCH_THRESHOLD)
    elif force_reject:
        decision = "reject"
        total = min(total, REVIEW_THRESHOLD - 0.01)
    elif weak_only_geo and not strong_identity:
        decision = "reject"
        total = min(total, REVIEW_THRESHOLD - 0.01)
        reasons.append("override=reject_geo_only")
    elif total >= MATCH_THRESHOLD and (strong_identity or (scores["name"] or 0) >= 0.7):
        decision = "match"
    elif total >= MATCH_THRESHOLD and not strong_identity:
        decision = "review"
        reasons.append("downgrade=weak_identity")
    elif total >= REVIEW_THRESHOLD:
        decision = "review"
    else:
        decision = "reject"

    for key, val in scores.items():
        reasons.append(f"{key}={val if val is None else round(val, 3)}")

    return PairScore(
        a_facility_id=int(a["id"]),
        b_facility_id=int(b["id"]),
        geo_score=scores["geo"],
        name_score=scores["name"],
        address_score=scores["address"],
        brand_score=scores["brand"],
        total_score=round(total, 4),
        decision=decision,
        reasons="; ".join(reasons),
    )
