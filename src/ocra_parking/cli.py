"""CLI for fetch / match / export / run."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ocra_parking.airports import DEFAULT_AIRPORTS, get_airport
from ocra_parking.matching import cluster_matches, generate_candidates, score_pair
from ocra_parking.providers import PROVIDER_NAMES, build_providers
from ocra_parking.storage.db import Database
from ocra_parking.storage.export import export_all

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAW = ROOT / "data" / "raw"
DEFAULT_DB = ROOT / "data" / "parking.db"
DEFAULT_EXPORT = ROOT / "data" / "exports"


def _project_local_window(
    airport: str,
    start: str,
    end: str,
) -> tuple[str, str]:
    """
    Interpret naive start/end as local airport time and emit ISO8601 with offset.
    Accepts 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DDTHH:MM:SS'.
    """
    meta = get_airport(airport)
    tz = ZoneInfo(meta.tz)

    def parse(s: str) -> datetime:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
            try:
                naive = datetime.strptime(s, fmt)
                return naive.replace(tzinfo=tz)
            except ValueError:
                continue
        raise ValueError(f"Invalid datetime: {s!r} (expected YYYY-MM-DDTHH:MM[:SS])")

    start_dt = parse(start)
    end_dt = parse(end)
    return start_dt.isoformat(), end_dt.isoformat()


def cmd_fetch(args: argparse.Namespace) -> int:
    airports = [a.upper() for a in args.airports]
    providers = build_providers(
        Path(args.raw_dir),
        offline=args.offline,
        names=tuple(args.providers) if args.providers else None,
    )
    db = Database(args.db)

    for iata in airports:
        get_airport(iata)
        window_start, window_end = _project_local_window(iata, args.start, args.end)
        print(f"== {iata}  {window_start} -> {window_end}")
        for provider in providers:
            print(f"  fetching {provider.name}...", end=" ", flush=True)
            try:
                raw = provider.load_or_fetch(
                    iata, window_start, window_end, force=args.force
                )
                raw_id = db.insert_raw(raw)
                facilities, quotes = provider.parse(raw)
                id_map: dict[str, int] = {}
                for fac in facilities:
                    fid = db.upsert_facility(fac, raw_response_id=raw_id)
                    id_map[fac.provider_facility_id] = fid
                for q in quotes:
                    fid = id_map.get(q.facility_provider_id)
                    if fid is None:
                        continue
                    db.insert_quote(q, fid)
                print(f"ok  facilities={len(facilities)} quotes={len(quotes)}")
            except Exception as exc:  # noqa: BLE001 - surface provider errors in CLI
                print(f"FAILED: {exc}")
                if args.strict:
                    raise
    db.close()
    return 0


def cmd_match(args: argparse.Namespace) -> int:
    db = Database(args.db)
    facilities = db.list_facilities()
    if not facilities:
        print("No facilities in database. Run fetch first.", file=sys.stderr)
        return 1

    print(f"Scoring {len(facilities)} facilities...")
    candidates = generate_candidates(facilities)
    print(f"  candidates: {len(candidates)}")
    pairs = [score_pair(a, b) for a, b in candidates]
    db.clear_matches()
    db.save_many_pairs(pairs)

    matches = [p for p in pairs if p.decision == "match"]
    reviews = [p for p in pairs if p.decision == "review"]
    rejects = [p for p in pairs if p.decision == "reject"]
    print(
        f"  pairs: match={len(matches)} review={len(reviews)} reject={len(rejects)}"
    )

    groups = cluster_matches(facilities, pairs)
    for g in groups:
        db.insert_group(g)
    print(f"  match groups: {len(groups)}")
    db.close()
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    db = Database(args.db)
    paths = export_all(db, Path(args.export_dir))
    for key, path in paths.items():
        print(f"  {key}: {path}")
    db.close()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    rc = cmd_fetch(args)
    if rc != 0:
        return rc
    rc = cmd_match(args)
    if rc != 0:
        return rc
    return cmd_export(args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ocra-parking",
        description="Fetch, normalize, and match airport parking facilities across providers.",
    )

    sub = p.add_subparsers(dest="command", required=True)

    def add_globals(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database path")
        sp.add_argument(
            "--raw-dir", default=str(DEFAULT_RAW), help="Raw payload cache directory"
        )
        sp.add_argument(
            "--export-dir",
            default=str(DEFAULT_EXPORT),
            help="CSV/JSON export directory",
        )
        sp.add_argument(
            "--offline",
            action="store_true",
            help="Replay cached raw payloads only (no network)",
        )
        sp.add_argument(
            "--force", action="store_true", help="Refetch even if cache exists"
        )
        sp.add_argument(
            "--strict", action="store_true", help="Abort on first provider error"
        )

    def add_common(sp: argparse.ArgumentParser) -> None:
        add_globals(sp)
        sp.add_argument(
            "--airports",
            nargs="+",
            default=list(DEFAULT_AIRPORTS),
            help="IATA codes (default: LAX ORD)",
        )
        sp.add_argument(
            "--start",
            default="2026-09-10T10:00",
            help="Local start datetime YYYY-MM-DDTHH:MM",
        )
        sp.add_argument(
            "--end",
            default="2026-09-13T18:00",
            help="Local end datetime YYYY-MM-DDTHH:MM",
        )
        sp.add_argument(
            "--providers",
            nargs="+",
            choices=list(PROVIDER_NAMES),
            help="Subset of providers to use",
        )

    fetch_p = sub.add_parser("fetch", help="Fetch + normalize into SQLite")
    add_common(fetch_p)
    fetch_p.set_defaults(func=cmd_fetch)

    match_p = sub.add_parser("match", help="Run matching on stored facilities")
    add_globals(match_p)
    match_p.set_defaults(func=cmd_match)

    export_p = sub.add_parser("export", help="Export CSV/JSON datasets")
    add_globals(export_p)
    export_p.set_defaults(func=cmd_export)

    run_p = sub.add_parser("run", help="fetch + match + export")
    add_common(run_p)
    run_p.set_defaults(func=cmd_run)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
