"""SQLite persistence for normalized facilities, quotes, and matches."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from ocra_parking.models import Facility, MatchGroup, PairScore, Quote, RawPayload

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    airport TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    url TEXT,
    fetched_at TEXT,
    payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facilities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    provider_facility_id TEXT NOT NULL,
    airport TEXT NOT NULL,
    name TEXT NOT NULL,
    operator TEXT,
    street TEXT,
    house_number TEXT,
    city TEXT,
    state TEXT,
    postal_code TEXT,
    lat REAL,
    lng REAL,
    distance_m REAL,
    parking_types TEXT,
    rating REAL,
    raw_response_id INTEGER,
    UNIQUE(provider, provider_facility_id, airport)
);

CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id INTEGER NOT NULL,
    airport TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    currency TEXT NOT NULL,
    total_price_cents INTEGER,
    price_basis TEXT NOT NULL,
    parking_type TEXT,
    available_spaces INTEGER,
    fetched_at TEXT,
    FOREIGN KEY(facility_id) REFERENCES facilities(id)
);

CREATE TABLE IF NOT EXISTS match_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    a_facility_id INTEGER NOT NULL,
    b_facility_id INTEGER NOT NULL,
    geo_score REAL,
    name_score REAL,
    address_score REAL,
    brand_score REAL,
    total_score REAL NOT NULL,
    decision TEXT NOT NULL,
    reasons TEXT,
    UNIQUE(a_facility_id, b_facility_id)
);

CREATE TABLE IF NOT EXISTS match_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    airport TEXT NOT NULL,
    confidence REAL NOT NULL,
    member_count INTEGER NOT NULL,
    flags TEXT
);

CREATE TABLE IF NOT EXISTS match_members (
    group_id INTEGER NOT NULL,
    facility_id INTEGER NOT NULL,
    PRIMARY KEY(group_id, facility_id),
    FOREIGN KEY(group_id) REFERENCES match_groups(id),
    FOREIGN KEY(facility_id) REFERENCES facilities(id)
);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def insert_raw(self, raw: RawPayload) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO raw_responses
              (provider, airport, window_start, window_end, url, fetched_at, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                raw.provider,
                raw.airport,
                raw.window_start,
                raw.window_end,
                raw.url,
                raw.fetched_at,
                json.dumps(raw.payload),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def upsert_facility(self, facility: Facility, raw_response_id: int | None = None) -> int:
        self.conn.execute(
            """
            INSERT INTO facilities (
              provider, provider_facility_id, airport, name, operator, street,
              house_number, city, state, postal_code, lat, lng, distance_m,
              parking_types, rating, raw_response_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider, provider_facility_id, airport) DO UPDATE SET
              name=excluded.name,
              operator=excluded.operator,
              street=excluded.street,
              house_number=excluded.house_number,
              city=excluded.city,
              state=excluded.state,
              postal_code=excluded.postal_code,
              lat=excluded.lat,
              lng=excluded.lng,
              distance_m=excluded.distance_m,
              parking_types=excluded.parking_types,
              rating=excluded.rating,
              raw_response_id=COALESCE(excluded.raw_response_id, facilities.raw_response_id)
            """,
            (
                facility.provider,
                facility.provider_facility_id,
                facility.airport,
                facility.name,
                facility.operator,
                facility.street,
                facility.house_number,
                facility.city,
                facility.state,
                facility.postal_code,
                facility.lat,
                facility.lng,
                facility.distance_m,
                facility.parking_types,
                facility.rating,
                raw_response_id if raw_response_id is not None else facility.raw_response_id,
            ),
        )
        row = self.conn.execute(
            """
            SELECT id FROM facilities
            WHERE provider=? AND provider_facility_id=? AND airport=?
            """,
            (facility.provider, facility.provider_facility_id, facility.airport),
        ).fetchone()
        self.conn.commit()
        facility.id = int(row["id"])
        return facility.id

    def insert_quote(self, quote: Quote, facility_id: int) -> int:
        # Replace existing quote for same facility+window
        self.conn.execute(
            """
            DELETE FROM quotes
            WHERE facility_id=? AND window_start=? AND window_end=?
            """,
            (facility_id, quote.window_start, quote.window_end),
        )
        cur = self.conn.execute(
            """
            INSERT INTO quotes (
              facility_id, airport, window_start, window_end, currency,
              total_price_cents, price_basis, parking_type, available_spaces, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                facility_id,
                quote.airport,
                quote.window_start,
                quote.window_end,
                quote.currency,
                quote.total_price_cents,
                quote.price_basis,
                quote.parking_type,
                quote.available_spaces,
                quote.fetched_at,
            ),
        )
        self.conn.commit()
        quote.facility_id = facility_id
        quote.id = int(cur.lastrowid)
        return quote.id

    def clear_matches(self) -> None:
        self.conn.executescript(
            """
            DELETE FROM match_members;
            DELETE FROM match_groups;
            DELETE FROM match_pairs;
            """
        )
        self.conn.commit()

    def insert_pair(self, pair: PairScore) -> None:
        a, b = sorted([pair.a_facility_id, pair.b_facility_id])
        self.conn.execute(
            """
            INSERT INTO match_pairs (
              a_facility_id, b_facility_id, geo_score, name_score, address_score,
              brand_score, total_score, decision, reasons
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(a_facility_id, b_facility_id) DO UPDATE SET
              geo_score=excluded.geo_score,
              name_score=excluded.name_score,
              address_score=excluded.address_score,
              brand_score=excluded.brand_score,
              total_score=excluded.total_score,
              decision=excluded.decision,
              reasons=excluded.reasons
            """,
            (
                a,
                b,
                pair.geo_score,
                pair.name_score,
                pair.address_score,
                pair.brand_score,
                pair.total_score,
                pair.decision,
                pair.reasons,
            ),
        )
        self.conn.commit()

    def insert_group(self, group: MatchGroup) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO match_groups (airport, confidence, member_count, flags)
            VALUES (?, ?, ?, ?)
            """,
            (
                group.airport,
                group.confidence,
                len(group.member_facility_ids),
                ",".join(group.flags) if group.flags else None,
            ),
        )
        group_id = int(cur.lastrowid)
        for fid in group.member_facility_ids:
            self.conn.execute(
                "INSERT INTO match_members (group_id, facility_id) VALUES (?, ?)",
                (group_id, fid),
            )
        self.conn.commit()
        group.id = group_id
        return group_id

    def list_facilities(self, airport: str | None = None) -> list[dict[str, Any]]:
        if airport:
            rows = self.conn.execute(
                "SELECT * FROM facilities WHERE airport=? ORDER BY provider, name",
                (airport.upper(),),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM facilities ORDER BY airport, provider, name"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_quotes(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT q.*, f.provider, f.provider_facility_id, f.name AS facility_name
            FROM quotes q
            JOIN facilities f ON f.id = q.facility_id
            ORDER BY q.airport, f.provider, f.name
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def list_pairs(self, decision: str | None = None) -> list[dict[str, Any]]:
        if decision:
            rows = self.conn.execute(
                "SELECT * FROM match_pairs WHERE decision=? ORDER BY total_score DESC",
                (decision,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM match_pairs ORDER BY total_score DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_groups(self) -> list[dict[str, Any]]:
        groups = self.conn.execute(
            "SELECT * FROM match_groups ORDER BY airport, confidence DESC"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for g in groups:
            members = self.conn.execute(
                """
                SELECT f.* FROM match_members m
                JOIN facilities f ON f.id = m.facility_id
                WHERE m.group_id=?
                ORDER BY f.provider
                """,
                (g["id"],),
            ).fetchall()
            quotes = {}
            for m in members:
                q = self.conn.execute(
                    """
                    SELECT * FROM quotes WHERE facility_id=?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (m["id"],),
                ).fetchone()
                quotes[m["id"]] = dict(q) if q else None
            out.append(
                {
                    **dict(g),
                    "members": [dict(m) for m in members],
                    "quotes": quotes,
                }
            )
        return out

    def facility_lookup(self) -> dict[int, dict[str, Any]]:
        return {int(r["id"]): r for r in self.list_facilities()}

    def save_many_pairs(self, pairs: Iterable[PairScore]) -> None:
        for pair in pairs:
            self.insert_pair(pair)
