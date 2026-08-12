"""ParkWhiz v4 quotes provider (airport venues)."""

from __future__ import annotations

from typing import Any

from ocra_parking.airports import get_airport
from ocra_parking.models import Facility, Quote, RawPayload
from ocra_parking.normalize.text import extract_house_number
from ocra_parking.providers.base import Provider, utc_now_iso

BASE_URL = "https://api.parkwhiz.com/v4/quotes/"
FIELDS = (
    "quote::default,quote:shared,location::default,location:timezone,"
    "location:address2,location:description,location:site_url,location:rating_summary"
)


def _coords_from_location(loc: dict[str, Any]) -> tuple[float | None, float | None]:
    lat = loc.get("latitude")
    lng = loc.get("longitude")
    try:
        if lat is not None and lng is not None:
            return float(lat), float(lng)
    except (TypeError, ValueError):
        pass
    entrances = loc.get("entrances") or []
    for ent in entrances:
        coords = ent.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            try:
                return float(coords[0]), float(coords[1])
            except (TypeError, ValueError):
                continue
    return None, None


def _price_cents(option: dict[str, Any]) -> int | None:
    price = option.get("price")
    if isinstance(price, dict):
        usd = price.get("USD") or price.get("usd")
        if usd is not None:
            try:
                return int(round(float(usd) * 100))
            except (TypeError, ValueError):
                pass
    base = option.get("base_price")
    if isinstance(base, dict):
        usd = base.get("USD") or base.get("usd")
        if usd is not None:
            try:
                return int(round(float(usd) * 100))
            except (TypeError, ValueError):
                pass
    if isinstance(price, (int, float)):
        return int(round(float(price) * 100))
    return None


def _rating(loc: dict[str, Any]) -> float | None:
    summary = loc.get("rating_summary") or {}
    for key in ("average", "average_rating", "rating", "score"):
        if summary.get(key) is not None:
            try:
                return float(summary[key])
            except (TypeError, ValueError):
                return None
    return None


class ParkWhizProvider(Provider):
    name = "parkwhiz"

    def fetch_raw(self, airport: str, window_start: str, window_end: str) -> RawPayload:
        airport_meta = get_airport(airport)
        if airport_meta.parkwhiz_venue_id is None:
            raise ValueError(f"No ParkWhiz venue_id mapped for {airport}")
        params = {
            "q": f"venue_id:{airport_meta.parkwhiz_venue_id}",
            "start_time": window_start,
            "end_time": window_end,
            "fields": FIELDS,
        }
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
        payload = raw.payload
        if not isinstance(payload, list):
            return [], []

        facilities: list[Facility] = []
        quotes: list[Quote] = []
        seen: set[str] = set()

        for quote in payload:
            loc = (quote.get("_embedded") or {}).get("pw:location") or {}
            loc_id = str(loc.get("id") or quote.get("location_id") or "")
            if not loc_id or loc_id in seen:
                continue

            name = loc.get("name") or quote.get("name") or ""
            street = loc.get("address1")
            house = extract_house_number(street, name)
            lat, lng = _coords_from_location(loc)

            distance = None
            dist = (quote.get("distance") or {}).get("straight_line") or {}
            if dist.get("meters") is not None:
                try:
                    distance = float(dist["meters"])
                except (TypeError, ValueError):
                    distance = None

            options = quote.get("purchase_options") or []
            best_cents: int | None = None
            parking_type: str | None = None
            spaces: int | None = None
            for opt in options:
                cents = _price_cents(opt)
                if cents is None:
                    continue
                if best_cents is None or cents < best_cents:
                    best_cents = cents
                    amenities = opt.get("amenities") or []
                    if amenities:
                        parking_type = ", ".join(
                            str(a.get("name") or a.get("key") or a) if isinstance(a, dict) else str(a)
                            for a in amenities[:4]
                        )
                    avail = opt.get("space_availability") or {}
                    status = avail.get("status")
                    if status:
                        parking_type = (parking_type or "") + (f" ({status})" if parking_type else status)
                    if avail.get("spaces") is not None:
                        try:
                            spaces = int(avail["spaces"])
                        except (TypeError, ValueError):
                            spaces = None

            seen.add(loc_id)
            facilities.append(
                Facility(
                    provider=self.name,
                    provider_facility_id=loc_id,
                    airport=raw.airport,
                    name=name,
                    operator=None,
                    street=street,
                    house_number=house,
                    city=loc.get("city"),
                    state=loc.get("state"),
                    postal_code=loc.get("postal_code"),
                    lat=lat,
                    lng=lng,
                    distance_m=distance,
                    parking_types=parking_type,
                    rating=_rating(loc),
                )
            )
            quotes.append(
                Quote(
                    facility_provider=self.name,
                    facility_provider_id=loc_id,
                    airport=raw.airport,
                    window_start=raw.window_start,
                    window_end=raw.window_end,
                    currency=loc.get("currency") or "USD",
                    total_price_cents=best_cents,
                    price_basis="window_total",
                    parking_type=parking_type,
                    available_spaces=spaces,
                    fetched_at=raw.fetched_at,
                )
            )

        return facilities, quotes
