"""Tests for text normalization helpers."""

from ocra_parking.normalize.text import (
    canonicalize_name,
    canonicalize_street,
    extract_brand,
    extract_house_number,
)


def test_abbreviation_expansion():
    assert "boulevard" in canonicalize_street("5757 W. Century Blvd.")
    assert "west" in canonicalize_street("5757 W. Century Blvd.")


def test_noise_token_stripping():
    canon = canonicalize_name("QuikPark LAX Garage", "LAX")
    assert "quikpark" in canon or "quik" in canon
    assert "lax" not in canon.split()
    assert "garage" not in canon.split()
    assert "parking" not in canon.split()


def test_house_number_from_address():
    assert extract_house_number("9821 Vicksburg Ave.") == "9821"


def test_house_number_from_name():
    assert extract_house_number("105 Airport Parking") == "105"
    assert extract_house_number("405 Airport Parking") == "405"
    assert extract_house_number("5757 West Century Boulevard Parking") == "5757"


def test_brand_extraction():
    assert extract_brand("QuikPark LAX Garage") == "quikpark"
    assert extract_brand("The Parking Spot - LAX") == "theparkingspot"
    assert extract_brand("WallyPark Los Angeles") == "wallypark"
    assert extract_brand("Random Lot") is None
