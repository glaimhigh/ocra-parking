"""SpotHero airport parking search provider."""

from __future__ import annotations

from typing import Any

from ocra_parking.airports import get_airport
from ocra_parking.models import Facility, Quote, RawPayload
from ocra_parking.normalize.text import extract_house_number
from ocra_parking.providers.base import Provider, utc_now_iso

BASE_URL = "https://api.spothero.com/v2/search/airport"


def _pick_address(addresses: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not addresses:
        return None
    priority = ("physical", "search", "vehicle_entrance", "default_vehicle_entrance")
    for p in priority:
        for addr in addresses:
            types = addr.get("types") or []
            if p in types:
                return addr
    return addresses[0]


def _parking_types(common: dict[str, Any]) -> str | None:
    types = common.get("parking_types") or []
    if not types:
        return None
    names: list[str] = []
    for t in types:
        if isinstance(t, dict):
            names.append(str(t.get("display_name") or t.get("type") or t))
        else:
            names.append(str(t))
    return ", ".join(names) if names else None


def _rating(common: dict[str, Any]) -> float | None:
    rating = common.get("rating")
    if isinstance(rating, dict):
        val = rating.get("average") or rating.get("score") or rating.get("value")
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None
    try:
        return float(rating) if rating is not None else None
    except (TypeError, ValueError):
        return None


class SpotHeroProvider(Provider):
    name = "spothero"

    def fetch_raw(self, airport: str, window_start: str, window_end: str) -> RawPayload:
        get_airport(airport)  # validate
        # SpotHero accepts naive ISO local times; strip offset if present for the query.
        starts = window_start[:19]
        ends = window_end[:19]
        params = {"iata": airport.upper(), "starts": starts, "ends": ends}
        resp = self.get(BASE_URL, params=params)
        return RawPayload(
            provider=self.name,
            airport=airport.upper(),
            window_start=window_start,
            window_end=window_end,
            url=resp.url,
            fetched_at=utc_now_iso(),
            payload=resp.json(),
        )

    def parse(self, raw: RawPayload) -> tuple[list[Facility], list[Quote]]:
        payload = raw.payload or {}
        results = payload.get("results") or []
        facilities: list[Facility] = []
        quotes: list[Quote] = []

        for result in results:
            common = ((result.get("facility") or {}).get("common")) or {}
            if not common.get("id"):
                continue
            addresses = common.get("addresses") or []
            addr = _pick_address(addresses) or {}
            street = addr.get("street_address")
            name = common.get("title") or ""
            house = extract_house_number(street, name)

            distance = None
            dist_obj = result.get("distance") or {}
            if dist_obj.get("linear_meters") is not None:
                try:
                    distance = float(dist_obj["linear_meters"])
                except (TypeError, ValueError):
                    distance = None

            lat = addr.get("latitude")
            lng = addr.get("longitude")
            try:
                lat_f = float(lat) if lat is not None else None
                lng_f = float(lng) if lng is not None else None
            except (TypeError, ValueError):
                lat_f, lng_f = None, None

            facility = Facility(
                provider=self.name,
                provider_facility_id=str(common["id"]),
                airport=raw.airport,
                name=name,
                operator=common.get("operator_display_name"),
                street=street,
                house_number=house,
                city=addr.get("city") or common.get("city"),
                state=addr.get("state"),
                postal_code=addr.get("postal_code"),
                lat=lat_f,
                lng=lng_f,
                distance_m=distance,
                parking_types=_parking_types(common),
                rating=_rating(common),
            )
            facilities.append(facility)

            rates = result.get("rates") or []
            best_cents: int | None = None
            parking_type: str | None = None
            for rate in rates:
                quote = rate.get("quote") or {}
                total = quote.get("total_price") or {}
                value = total.get("value")
                if value is None:
                    continue
                try:
                    cents = int(value)
                except (TypeError, ValueError):
                    continue
                if best_cents is None or cents < best_cents:
                    best_cents = cents
                    airport_meta = rate.get("airport") or {}
                    parking_pass = airport_meta.get("parking_pass") or {}
                    parking_type = parking_pass.get("display_name") or parking_pass.get("type")

            availability = result.get("availability") or {}
            spaces = availability.get("available_spaces")
            try:
                spaces_i = int(spaces) if spaces is not None else None
            except (TypeError, ValueError):
                spaces_i = None

            quotes.append(
                Quote(
                    facility_provider=self.name,
                    facility_provider_id=str(common["id"]),
                    airport=raw.airport,
                    window_start=raw.window_start,
                    window_end=raw.window_end,
                    currency="USD",
                    total_price_cents=best_cents,
                    price_basis="window_total",
                    parking_type=parking_type,
                    available_spaces=spaces_i,
                    fetched_at=raw.fetched_at,
                )
            )

        return facilities, quotes
