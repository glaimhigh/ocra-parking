"""Geospatial helpers."""

from __future__ import annotations

import math


EARTH_RADIUS_M = 6_371_000.0


def haversine_m(
    lat1: float | None,
    lng1: float | None,
    lat2: float | None,
    lng2: float | None,
) -> float | None:
    """Great-circle distance in meters, or None if any coordinate is missing."""
    if lat1 is None or lng1 is None or lat2 is None or lng2 is None:
        return None
    rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlng / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def geo_score(distance_m: float | None, cap_m: float = 800.0) -> float | None:
    """Map distance to [0,1]; None if distance unknown."""
    if distance_m is None:
        return None
    return max(0.0, 1.0 - min(distance_m, cap_m) / cap_m)
