"""Tests for facility pair scoring."""

from ocra_parking.matching.score import MATCH_THRESHOLD, REVIEW_THRESHOLD, score_pair


def _fac(**kwargs):
    base = {
        "id": 1,
        "provider": "a",
        "provider_facility_id": "1",
        "airport": "LAX",
        "name": "Lot",
        "operator": None,
        "street": None,
        "house_number": None,
        "city": None,
        "state": None,
        "postal_code": None,
        "lat": None,
        "lng": None,
    }
    base.update(kwargs)
    return base


def test_quikpark_true_pair():
    a = _fac(
        id=1,
        provider="parkwhiz",
        name="QuikPark LAX Garage",
        street="9821 Vicksburg Ave.",
        house_number="9821",
        lat=33.946323,
        lng=-118.394281,
    )
    b = _fac(
        id=2,
        provider="cheap_airport_parking",
        name="QuikPark LAX",
        lat=33.9468077,
        lng=-118.3945883,
    )
    pair = score_pair(a, b)
    assert pair.decision == "match"
    assert pair.total_score >= MATCH_THRESHOLD
    assert pair.brand_score == 1.0


def test_numbered_lots_false_pair():
    a = _fac(
        id=3,
        provider="cheap_airport_parking",
        name="105 Airport Parking",
        house_number="105",
        lat=33.944965,
        lng=-118.371124,
    )
    b = _fac(
        id=4,
        provider="spothero",
        name="405 Airport Parking",
        house_number="405",
        lat=33.9469222,
        lng=-118.3695611,
    )
    pair = score_pair(a, b)
    assert pair.decision == "reject"
    assert pair.total_score < REVIEW_THRESHOLD


def test_missing_address_renormalization():
    a = _fac(
        id=5,
        provider="parkwhiz",
        name="PreFlight Airport Parking Garage ORD",
        street="2604 N Mannheim Rd",
        house_number="2604",
        lat=41.9740,
        lng=-87.8850,
    )
    b = _fac(
        id=6,
        provider="cheap_airport_parking",
        name="PreFlight Airport Parking",
        lat=41.9742,
        lng=-87.8852,
    )
    pair = score_pair(a, b)
    # Address may be partial/absent on CAP; score should still be able to match on geo+name+brand
    assert pair.decision in {"match", "review"}
    assert pair.total_score >= REVIEW_THRESHOLD


def test_missing_coordinate_name_path():
    a = _fac(
        id=7,
        provider="parkwhiz",
        name="WallyPark LAX",
        street="10001 S La Cienega Blvd",
        house_number="10001",
    )
    b = _fac(
        id=8,
        provider="spothero",
        name="WallyPark - Covered Self Park",
        street="10001 S La Cienega Blvd",
        house_number="10001",
    )
    pair = score_pair(a, b)
    assert pair.geo_score is None
    assert pair.decision == "match"
