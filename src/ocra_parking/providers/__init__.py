"""Provider registry."""

from __future__ import annotations

from pathlib import Path

import requests

from ocra_parking.providers.base import Provider
from ocra_parking.providers.cheap_airport_parking import CheapAirportParkingProvider
from ocra_parking.providers.parkwhiz import ParkWhizProvider
from ocra_parking.providers.spothero import SpotHeroProvider

PROVIDER_NAMES = ("spothero", "parkwhiz", "cheap_airport_parking")


def build_providers(
    raw_dir: Path,
    *,
    offline: bool = False,
    names: tuple[str, ...] | None = None,
    session: requests.Session | None = None,
) -> list[Provider]:
    wanted = names or PROVIDER_NAMES
    registry = {
        "spothero": SpotHeroProvider,
        "parkwhiz": ParkWhizProvider,
        "cheap_airport_parking": CheapAirportParkingProvider,
    }
    providers: list[Provider] = []
    for name in wanted:
        cls = registry.get(name)
        if cls is None:
            raise KeyError(f"Unknown provider: {name}")
        providers.append(cls(raw_dir=raw_dir, offline=offline, session=session))
    return providers
