"""CSV/JSON export helpers."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ocra_parking.storage.db import Database


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in fields})


def export_all(db: Database, export_dir: Path) -> dict[str, Path]:
    export_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    facilities = db.list_facilities()
    fac_path = export_dir / "normalized_facilities.csv"
    _write_csv(fac_path, facilities)
    paths["facilities"] = fac_path

    quotes = db.list_quotes()
    quotes_path = export_dir / "quotes.csv"
    _write_csv(quotes_path, quotes)
    paths["quotes"] = quotes_path

    pairs = db.list_pairs()
    pairs_path = export_dir / "match_pairs.csv"
    _write_csv(pairs_path, pairs)
    paths["pairs"] = pairs_path

    groups = db.list_groups()
    providers = sorted({f["provider"] for f in facilities})
    match_rows: list[dict[str, Any]] = []
    matched_ids: set[int] = set()

    # Stable column set so early groups without ParkWhiz don't drop later columns.
    base_fields = ["group_id", "airport", "confidence", "member_count", "flags"]
    provider_fields: list[str] = []
    for pid in providers:
        provider_fields.extend(
            [
                f"{pid}_facility_id",
                f"{pid}_name",
                f"{pid}_db_id",
                f"{pid}_price_cents",
                f"{pid}_price_basis",
                f"{pid}_price_usd",
            ]
        )

    for g in groups:
        row: dict[str, Any] = {
            "group_id": g["id"],
            "airport": g["airport"],
            "confidence": g["confidence"],
            "member_count": g["member_count"],
            "flags": g.get("flags"),
        }
        for pid in providers:
            for suffix in (
                "facility_id",
                "name",
                "db_id",
                "price_cents",
                "price_basis",
                "price_usd",
            ):
                row[f"{pid}_{suffix}"] = None

        for member in g["members"]:
            pid = member["provider"]
            matched_ids.add(int(member["id"]))
            row[f"{pid}_facility_id"] = member["provider_facility_id"]
            row[f"{pid}_name"] = member["name"]
            row[f"{pid}_db_id"] = member["id"]
            q = (g.get("quotes") or {}).get(member["id"])
            if q:
                cents = q.get("total_price_cents")
                row[f"{pid}_price_cents"] = cents
                row[f"{pid}_price_basis"] = q.get("price_basis")
                row[f"{pid}_price_usd"] = (
                    round(cents / 100, 2) if cents is not None else None
                )
        match_rows.append(row)

    matches_csv = export_dir / "matches.csv"
    _write_csv(matches_csv, match_rows, fieldnames=base_fields + provider_fields)
    paths["matches_csv"] = matches_csv

    matches_json = export_dir / "matches.json"
    matches_json.write_text(json.dumps(groups, indent=2, default=str), encoding="utf-8")
    paths["matches_json"] = matches_json

    unmatched = [f for f in facilities if int(f["id"]) not in matched_ids]
    unmatched_path = export_dir / "unmatched.csv"
    _write_csv(unmatched_path, unmatched)
    paths["unmatched"] = unmatched_path

    return paths
