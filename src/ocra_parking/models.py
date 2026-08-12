"""Shared dataclasses for the parking pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RawPayload:
    provider: str
    airport: str
    window_start: str
    window_end: str
    url: str
    fetched_at: str
    payload: Any  # JSON-serializable (dict/list/str)


@dataclass
class Facility:
    provider: str
    provider_facility_id: str
    airport: str
    name: str
    operator: str | None = None
    street: str | None = None
    house_number: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    lat: float | None = None
    lng: float | None = None
    distance_m: float | None = None
    parking_types: str | None = None
    rating: float | None = None
    raw_response_id: int | None = None
    # Filled after DB upsert
    id: int | None = None


@dataclass
class Quote:
    facility_provider: str
    facility_provider_id: str
    airport: str
    window_start: str
    window_end: str
    currency: str
    total_price_cents: int | None
    price_basis: str  # window_total | daily_from
    parking_type: str | None = None
    available_spaces: int | None = None
    fetched_at: str | None = None
    facility_id: int | None = None
    id: int | None = None


@dataclass
class PairScore:
    a_facility_id: int
    b_facility_id: int
    geo_score: float | None
    name_score: float | None
    address_score: float | None
    brand_score: float | None
    total_score: float
    decision: str  # match | review | reject
    reasons: str


@dataclass
class MatchGroup:
    airport: str
    confidence: float
    member_facility_ids: list[int] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    id: int | None = None
