"""Cheap Airport Parking provider via date-aware find.php HTML results."""

from __future__ import annotations

import calendar
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlencode

from ocra_parking.airports import get_airport
from ocra_parking.models import Facility, Quote, RawPayload
from ocra_parking.normalize.text import extract_house_number
from ocra_parking.providers.base import DEFAULT_UA, Provider, utc_now_iso

BASE = "https://www.cheapairportparking.org"
FIND_URL = f"{BASE}/parking/find.php"

HTML_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}

# find.php listing blocks (date-aware results page)
LISTING_RE = re.compile(
    r'<div id="newId-\d+"\s+class="listing\b[^"]*"(?P<body>.*?)<!---\s*END Listing\s*--->',
    re.IGNORECASE | re.DOTALL,
)
LOT_NAME_RE = re.compile(
    r'class="lot-name"[^>]*>(?P<name>[^<]+)</div>',
    re.IGNORECASE,
)
PARK_TYPE_RE = re.compile(
    r'class="park-type">(?P<ptype>.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
GOTO_MAP_RE = re.compile(
    r"gotoMap\([^,]+,\s*(?P<id>\d+),\s*(?P<lat>-?\d+(?:\.\d+)?),\s*(?P<lng>-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
ID_LOT_RE = re.compile(r'name="id_lot"\s+value="(?P<id>\d+)"', re.IGNORECASE)
ID_PARK_RE = re.compile(r'name="id_park"\s+value="(?P<id>\d+)"', re.IGNORECASE)
TOTAL_RE = re.compile(
    r'\$(\d+)</span><span[^>]*>\.(\d{2})\s*total</span>',
    re.IGNORECASE,
)
TOTAL_ALT_RE = re.compile(
    r'\$(\d+\.\d{2})\s*total',
    re.IGNORECASE,
)
RATING_RE = re.compile(r'class="rating\s+my([0-9]+)-([0-9]+)"', re.IGNORECASE)
AVAILABLE_RE = re.compile(r'\bavailable\b', re.IGNORECASE)

# Legacy static airport-page JS embeds (fallback)
LATLNG_RE = re.compile(
    r"myLatLng\[(\d+)\]\s*=\s*new\s+google\.maps\.LatLng\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)",
    re.IGNORECASE,
)
CONTENT_RE = re.compile(
    r"contentString\[(\d+)\]\s*=\s*'(.*?)'\s*;",
    re.IGNORECASE | re.DOTALL,
)
NAME_RE = re.compile(r'class="g-popup-name">([^<]+)<', re.IGNORECASE)
PRICE_RE = re.compile(r"From\s*<b>\$([0-9]+(?:\.[0-9]{2})?)</b>", re.IGNORECASE)
CLK_RE = re.compile(r"clk\((\d+)\)", re.IGNORECASE)
TYPE_RE = re.compile(
    r"</b></div>\s*<div>(.*?)</div>\s*<div class=\"g-button\">",
    re.IGNORECASE | re.DOTALL,
)


def _strip_tags(text: str) -> str:
    text = unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split()).strip()


def _parse_window_local(iso_dt: str) -> datetime:
    """Parse ISO datetime (with or without offset) into a naive local wall time."""
    cleaned = iso_dt.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=None)


def _nice_date(dt: datetime) -> str:
    # CAP uses "Sep 10" style (abbreviated month, no leading zero on day).
    return f"{calendar.month_abbr[dt.month]} {dt.day}"


def _build_find_params(airport: str, window_start: str, window_end: str) -> dict[str, str]:
    start = _parse_window_local(window_start)
    end = _parse_window_local(window_end)
    return {
        "airport": airport.upper(),
        "FromDateNice": _nice_date(start),
        "FromDate": start.strftime("%m/%d/%Y"),
        "from_time": str(start.hour),
        "ToDateNice": _nice_date(end),
        "ToDate": end.strftime("%m/%d/%Y"),
        "to_time": str(end.hour),
        "promo": "",
        "id_lot": "",
    }


def _parse_total_cents(block: str) -> int | None:
    m = TOTAL_RE.search(block)
    if m:
        return int(m.group(1)) * 100 + int(m.group(2))
    m = TOTAL_ALT_RE.search(block)
    if m:
        return int(round(float(m.group(1)) * 100))
    return None


def _parse_find_listings(html: str) -> list[dict]:
    lots: list[dict] = []
    seen: set[str] = set()

    matches = list(LISTING_RE.finditer(html))
    if matches:
        sources: list[tuple[str, str]] = [
            (html[m.start() : m.start() + 180], m.group("body")) for m in matches
        ]
    else:
        # Some pages omit the END Listing marker; fall back to softer splits.
        sources = []
        for part in re.split(r'(?=<div id="newId-\d+"\s+class="listing\b)', html):
            if 'class="lot-name"' not in part:
                continue
            sources.append((part[:180], part))

    for open_tag, block in sources:
        name_m = LOT_NAME_RE.search(block)
        if not name_m:
            continue
        name = _strip_tags(name_m.group("name"))
        if not name:
            continue

        map_m = GOTO_MAP_RE.search(block)
        lot_id = None
        lat = lng = None
        if map_m:
            lot_id = map_m.group("id")
            lat = float(map_m.group("lat"))
            lng = float(map_m.group("lng"))
        if lot_id is None:
            park_m = ID_PARK_RE.search(block) or ID_LOT_RE.search(block)
            if park_m:
                lot_id = park_m.group("id")
        if not lot_id or lot_id in seen:
            continue
        seen.add(lot_id)

        ptype_m = PARK_TYPE_RE.search(block)
        parking_types = _strip_tags(ptype_m.group("ptype")) if ptype_m else None

        rating = None
        rating_m = RATING_RE.search(block)
        if rating_m:
            rating = float(f"{rating_m.group(1)}.{rating_m.group(2)}")

        lots.append(
            {
                "lot_id": str(lot_id),
                "name": name,
                "lat": lat,
                "lng": lng,
                "parking_types": parking_types or None,
                "rating": rating,
                "price_cents": _parse_total_cents(block),
                "price_basis": "window_total",
                "available": bool(AVAILABLE_RE.search(open_tag)),
            }
        )
    return lots


def _parse_legacy_static(html: str) -> list[dict]:
    """Fallback for the date-insensitive /<slug> marketing page."""
    coords: dict[int, tuple[float, float]] = {}
    for m in LATLNG_RE.finditer(html):
        coords[int(m.group(1))] = (float(m.group(2)), float(m.group(3)))

    lots: list[dict] = []
    seen: set[str] = set()
    for m in CONTENT_RE.finditer(html):
        idx = int(m.group(1))
        popup_html = unescape(m.group(2).replace("\\'", "'").replace('\\"', '"'))
        name_m = NAME_RE.search(popup_html)
        if not name_m:
            continue
        name = name_m.group(1).strip()
        clk_m = CLK_RE.search(popup_html)
        lot_id = clk_m.group(1) if clk_m else str(idx)
        if lot_id in seen:
            lot_id = f"{lot_id}-{idx}"
        seen.add(lot_id)

        price_m = PRICE_RE.search(popup_html)
        price_cents = int(round(float(price_m.group(1)) * 100)) if price_m else None

        rating = None
        rating_m = RATING_RE.search(popup_html)
        if rating_m:
            rating = float(f"{rating_m.group(1)}.{rating_m.group(2)}")

        parking_types = None
        type_m = TYPE_RE.search(popup_html)
        if type_m:
            raw_type = re.sub(r"<br\s*/?>", ", ", type_m.group(1), flags=re.IGNORECASE)
            parking_types = _strip_tags(raw_type) or None

        lat = lng = None
        if idx in coords:
            lat, lng = coords[idx]

        lots.append(
            {
                "lot_id": str(lot_id),
                "name": name,
                "lat": lat,
                "lng": lng,
                "parking_types": parking_types,
                "rating": rating,
                "price_cents": price_cents,
                "price_basis": "daily_from",
                "available": True,
            }
        )
    return lots


class CheapAirportParkingProvider(Provider):
    name = "cheap_airport_parking"

    def fetch_raw(self, airport: str, window_start: str, window_end: str) -> RawPayload:
        airport_meta = get_airport(airport)
        if not airport_meta.cap_slug:
            raise ValueError(f"No CAP slug mapped for {airport}")

        headers = {
            **HTML_HEADERS,
            "User-Agent": self.session.headers.get("User-Agent") or DEFAULT_UA,
            "Referer": f"{BASE}/",
        }

        # find.php 302s to /?ref=find unless the browser already has an id_visit cookie.
        home = self.session.get(f"{BASE}/", headers=headers, timeout=30)
        home.raise_for_status()

        params = _build_find_params(airport, window_start, window_end)
        resp = self.session.get(
            FIND_URL,
            params=params,
            headers={
                **headers,
                "Referer": f"{BASE}/",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-User": "?1",
            },
            timeout=45,
            allow_redirects=False,
        )

        # If we still got bounced, follow once after accepting cookies from the 302.
        if resp.status_code in {301, 302, 303, 307, 308}:
            # Retry after homepage cookies; some responses bounce once.
            resp = self.session.get(
                FIND_URL,
                params=params,
                headers=headers,
                timeout=45,
                allow_redirects=True,
            )
        resp.raise_for_status()

        if "lot-name" not in resp.text and "find.php" not in str(resp.url):
            raise RuntimeError(
                "CAP find.php did not return a results page "
                f"(status={resp.status_code}, url={resp.url}, bytes={len(resp.text)}). "
                "Without a session cookie it redirects to the homepage."
            )

        html_name = f"{self.name}_{airport.upper()}_{window_start}_{window_end}.html"
        html_name = html_name.replace(":", "").replace("+", "p")
        html_path = self.raw_dir / html_name
        html_path.write_text(resp.text, encoding="utf-8")

        return RawPayload(
            provider=self.name,
            airport=airport.upper(),
            window_start=window_start,
            window_end=window_end,
            url=str(resp.url) if resp.history else f"{FIND_URL}?{urlencode(params)}",
            fetched_at=utc_now_iso(),
            payload={
                "html_file": html_path.name,
                "html_chars": len(resp.text),
                "source": "find.php",
                "query": params,
            },
        )

    def _load_html(self, raw: RawPayload) -> str:
        payload = raw.payload
        if isinstance(payload, str):
            return payload
        if not isinstance(payload, dict):
            return ""
        if payload.get("html"):
            return str(payload["html"])
        html_file = payload.get("html_file")
        if html_file:
            path = Path(self.raw_dir) / html_file
            if path.exists():
                return path.read_text(encoding="utf-8")
            alt = Path(html_file)
            if alt.exists():
                return alt.read_text(encoding="utf-8")
        return ""

    def parse(self, raw: RawPayload) -> tuple[list[Facility], list[Quote]]:
        html = self._load_html(raw)
        lots = _parse_find_listings(html)
        if not lots:
            lots = _parse_legacy_static(html)

        facilities: list[Facility] = []
        quotes: list[Quote] = []
        for lot in lots:
            house = extract_house_number(lot["name"])
            facilities.append(
                Facility(
                    provider=self.name,
                    provider_facility_id=lot["lot_id"],
                    airport=raw.airport,
                    name=lot["name"],
                    operator=None,
                    street=None,
                    house_number=house,
                    city=None,
                    state=None,
                    postal_code=None,
                    lat=lot["lat"],
                    lng=lot["lng"],
                    distance_m=None,
                    parking_types=lot["parking_types"],
                    rating=lot["rating"],
                )
            )
            quotes.append(
                Quote(
                    facility_provider=self.name,
                    facility_provider_id=lot["lot_id"],
                    airport=raw.airport,
                    window_start=raw.window_start,
                    window_end=raw.window_end,
                    currency="USD",
                    total_price_cents=lot["price_cents"],
                    price_basis=lot["price_basis"],
                    parking_type=lot["parking_types"],
                    available_spaces=None,
                    fetched_at=raw.fetched_at,
                )
            )
        return facilities, quotes
