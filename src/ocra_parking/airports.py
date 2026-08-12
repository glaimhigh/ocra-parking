"""Airport registry: IATA code -> metadata used by providers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Airport:
    iata: str
    name: str
    lat: float
    lng: float
    tz: str
    parkwhiz_venue_id: int | None
    cap_slug: str | None


# Primary run airports: LAX, ORD. Extras kept for easy expansion.
AIRPORTS: dict[str, Airport] = {
    "LAX": Airport(
        iata="LAX",
        name="Los Angeles International Airport",
        lat=33.9416,
        lng=-118.4085,
        tz="America/Los_Angeles",
        parkwhiz_venue_id=12,
        cap_slug="lax",
    ),
    "ORD": Airport(
        iata="ORD",
        name="Chicago O'Hare International Airport",
        lat=41.9742,
        lng=-87.9073,
        tz="America/Chicago",
        parkwhiz_venue_id=5,
        cap_slug="ord",
    ),
    "SEA": Airport(
        iata="SEA",
        name="Seattle-Tacoma International Airport",
        lat=47.4502,
        lng=-122.3088,
        tz="America/Los_Angeles",
        parkwhiz_venue_id=14,
        cap_slug="sea",
    ),
    "ATL": Airport(
        iata="ATL",
        name="Hartsfield-Jackson Atlanta International Airport",
        lat=33.6407,
        lng=-84.4277,
        tz="America/New_York",
        parkwhiz_venue_id=21,
        cap_slug="atl",
    ),
    "DEN": Airport(
        iata="DEN",
        name="Denver International Airport",
        lat=39.8561,
        lng=-104.6737,
        tz="America/Denver",
        parkwhiz_venue_id=11,
        cap_slug="den",
    ),
}

DEFAULT_AIRPORTS = ("LAX", "ORD")


def get_airport(iata: str) -> Airport:
    code = iata.upper().strip()
    if code not in AIRPORTS:
        raise KeyError(f"Unknown airport IATA code: {iata!r}")
    return AIRPORTS[code]
