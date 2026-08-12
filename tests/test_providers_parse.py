"""Provider parser tests against committed fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ocra_parking.models import RawPayload
from ocra_parking.providers.cheap_airport_parking import CheapAirportParkingProvider
from ocra_parking.providers.parkwhiz import ParkWhizProvider
from ocra_parking.providers.spothero import SpotHeroProvider

FIXTURES = Path(__file__).parent / "fixtures"


def _load_raw(name: str) -> RawPayload:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return RawPayload(**data)


@pytest.fixture(scope="module")
def raw_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("raw")


def test_spothero_parse():
    raw = _load_raw("spothero_lax_sample.json")
    provider = SpotHeroProvider(raw_dir=FIXTURES, offline=True)
    facilities, quotes = provider.parse(raw)
    assert len(facilities) >= 1
    fac = facilities[0]
    assert fac.provider == "spothero"
    assert fac.lat is not None and fac.lng is not None
    assert fac.name
    assert quotes[0].price_basis == "window_total"
    assert quotes[0].total_price_cents is not None
    assert quotes[0].total_price_cents > 0


def test_parkwhiz_parse_uses_entrances_for_coords():
    raw = _load_raw("parkwhiz_lax_sample.json")
    provider = ParkWhizProvider(raw_dir=FIXTURES, offline=True)
    facilities, quotes = provider.parse(raw)
    assert len(facilities) >= 1
    fac = next(f for f in facilities if f.name.startswith("QuikPark"))
    assert fac.lat is not None and fac.lng is not None
    assert fac.street
    assert quotes[0].price_basis == "window_total"
    assert any(q.total_price_cents and q.total_price_cents > 0 for q in quotes)


def test_cap_parse_find_php_window_totals():
    raw = _load_raw("cheap_airport_parking_lax_sample.json")
    provider = CheapAirportParkingProvider(raw_dir=FIXTURES, offline=True)
    facilities, quotes = provider.parse(raw)
    assert len(facilities) >= 2
    assert all(f.lat is not None for f in facilities)
    assert any(f.name.lower().startswith("quikpark") for f in facilities)
    assert all(q.price_basis == "window_total" for q in quotes)
    assert any(q.total_price_cents and q.total_price_cents > 1000 for q in quotes)
