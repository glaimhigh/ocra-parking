"""Provider ABC and shared HTTP helpers."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ocra_parking.models import Facility, Quote, RawPayload

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def cache_path(raw_dir: Path, provider: str, airport: str, window_start: str, window_end: str) -> Path:
    safe_start = window_start.replace(":", "").replace("+", "p")
    safe_end = window_end.replace(":", "").replace("+", "p")
    return raw_dir / f"{provider}_{airport}_{safe_start}_{safe_end}.json"


class Provider(ABC):
    name: str

    def __init__(self, raw_dir: Path, offline: bool = False, session: requests.Session | None = None):
        self.raw_dir = Path(raw_dir)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.offline = offline
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", DEFAULT_UA)
        self.session.headers.setdefault("Accept", "application/json")

    def load_or_fetch(
        self,
        airport: str,
        window_start: str,
        window_end: str,
        *,
        force: bool = False,
    ) -> RawPayload:
        path = cache_path(self.raw_dir, self.name, airport, window_start, window_end)
        if path.exists() and not force:
            data = json.loads(path.read_text(encoding="utf-8"))
            return RawPayload(**data)
        if self.offline:
            raise FileNotFoundError(
                f"Offline mode: missing cached payload at {path}. "
                "Run without --offline first, or commit data/raw snapshots."
            )
        raw = self.fetch_raw(airport, window_start, window_end)
        path.write_text(
            json.dumps(
                {
                    "provider": raw.provider,
                    "airport": raw.airport,
                    "window_start": raw.window_start,
                    "window_end": raw.window_end,
                    "url": raw.url,
                    "fetched_at": raw.fetched_at,
                    "payload": raw.payload,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return raw

    @abstractmethod
    def fetch_raw(self, airport: str, window_start: str, window_end: str) -> RawPayload:
        ...

    @abstractmethod
    def parse(self, raw: RawPayload) -> tuple[list[Facility], list[Quote]]:
        ...

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 30.0,
        retries: int = 5,
    ) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            resp = self.session.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code != 429 and resp.status_code < 500:
                resp.raise_for_status()
                return resp
            last_exc = requests.HTTPError(
                f"{resp.status_code} for {resp.url}", response=resp
            )
            retry_after = resp.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = int(retry_after)
            else:
                delay = min(90, 2 ** attempt * 5)
            time.sleep(delay)
        assert last_exc is not None
        raise last_exc
