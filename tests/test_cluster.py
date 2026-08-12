"""Tests for union-find clustering and provider collision handling."""

from ocra_parking.matching.cluster import cluster_matches
from ocra_parking.models import PairScore


def _fac(fid, provider, name="Lot", airport="LAX"):
    return {
        "id": fid,
        "provider": provider,
        "provider_facility_id": str(fid),
        "airport": airport,
        "name": name,
    }


def _pair(a, b, score=0.9, decision="match"):
    return PairScore(
        a_facility_id=a,
        b_facility_id=b,
        geo_score=0.9,
        name_score=0.9,
        address_score=0.9,
        brand_score=1.0,
        total_score=score,
        decision=decision,
        reasons="test",
    )


def test_transitive_grouping():
    facilities = [
        _fac(1, "spothero"),
        _fac(2, "parkwhiz"),
        _fac(3, "cheap_airport_parking"),
    ]
    pairs = [_pair(1, 2, 0.91), _pair(2, 3, 0.88)]
    groups = cluster_matches(facilities, pairs)
    assert len(groups) == 1
    assert set(groups[0].member_facility_ids) == {1, 2, 3}


def test_provider_collision_keeps_strongest():
    # Two SpotHero products for the same physical garage, both match ParkWhiz.
    facilities = [
        _fac(10, "spothero", "Rose Hotel - Uncovered"),
        _fac(11, "spothero", "Rose Hotel - Covered"),
        _fac(20, "parkwhiz", "Rose Hotel Garage"),
    ]
    pairs = [
        _pair(10, 20, 0.95),
        _pair(11, 20, 0.86),
    ]
    groups = cluster_matches(facilities, pairs)
    assert len(groups) == 1
    members = set(groups[0].member_facility_ids)
    assert 20 in members
    assert 10 in members  # higher score into the component
    assert 11 not in members
    assert any("provider_collision:spothero" in f for f in groups[0].flags)


def test_review_pairs_do_not_cluster():
    facilities = [_fac(1, "spothero"), _fac(2, "parkwhiz")]
    pairs = [_pair(1, 2, 0.7, decision="review")]
    groups = cluster_matches(facilities, pairs)
    assert groups == []
