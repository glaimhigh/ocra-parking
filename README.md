# Ocra Parking — Cross-Provider Location Matching

Take-home solution for matching airport parking facilities across **SpotHero**, **ParkWhiz**, and **Cheap Airport Parking**.

## What this does

1. Fetches availability/pricing for **LAX** and **ORD** over the same date/time window
2. Normalizes provider responses into a shared facility + quote schema in **SQLite**
3. Matches the same physical lots across providers with an explainable weighted scorer
4. Exports CSV/JSON datasets of normalized data, matches, and unmatched facilities

## Setup

Requires **Python 3.12+**.

```bash
python -m pip install -e ".[dev]"
```

On Windows, `tzdata` is required (already listed in dependencies) so `zoneinfo` can resolve airport timezones.

## Quick start

End-to-end (fetch + match + export), using the committed raw snapshots if present:

```bash
# Offline replay of committed data/raw (no network)
python -m ocra_parking.cli run --offline

# Live fetch (hits provider APIs; may rate-limit)
python -m ocra_parking.cli run --force
```

Individual steps:

```bash
python -m ocra_parking.cli fetch --airports LAX ORD --start 2026-09-10T10:00 --end 2026-09-13T18:00
python -m ocra_parking.cli match
python -m ocra_parking.cli export
```

Outputs land in:

| Path                                        | Contents                                                  |
| ------------------------------------------- | --------------------------------------------------------- |
| `data/parking.db`                           | SQLite database                                           |
| `data/raw/`                                 | Cached raw provider payloads                              |
| `data/exports/normalized_facilities.csv`    | Normalized facilities                                     |
| `data/exports/quotes.csv`                   | Quotes with `price_basis`                                 |
| `data/exports/matches.csv` / `matches.json` | Matched facility groups                                   |
| `data/exports/unmatched.csv`                | Facilities with no cross-provider match                   |
| `data/exports/match_pairs.csv`              | All scored pairs (match/review/reject) for explainability |

## API discovery

### SpotHero

Public JSON search (no auth):

```
GET https://api.spothero.com/v2/search/airport?iata=LAX&starts=2026-09-10T10:00:00&ends=2026-09-13T18:00:00
```

- Facility metadata: `results[].facility.common` (`id`, `title`, `operator_display_name`, `addresses[]`, …)
- Coordinates live on address objects tagged `physical` / `search` / `vehicle_entrance`
- Window total price: `results[].rates[].quote.total_price.value` in **cents**

### ParkWhiz

Public v4 quotes API (no auth). Airports are **venues**, not free-text IATA codes:

```
GET https://api.parkwhiz.com/v4/venues/          # discover venue ids (LAX=12, ORD=5, …)
GET https://api.parkwhiz.com/v4/quotes/?q=venue_id:12&start_time=...&end_time=...&fields=...
```

Dead ends encountered during discovery:

- `q=airport:LAX` → `invalid_query`
- `q=coordinates:lat,lng` near LAX often returns `[]` (low/no inventory for that query form)
- Top-level `latitude`/`longitude` on locations are frequently **null**; coordinates come from `entrances[0].coordinates`

Price is a dollar string under `purchase_options[].price.USD`.

### Cheap Airport Parking

No JSON API — results are HTML — but there **is** a date-aware search endpoint:

```
GET https://www.cheapairportparking.org/          # seed id_visit session cookie
GET https://www.cheapairportparking.org/parking/find.php
    ?airport=LAX
    &FromDateNice=Sep+10&FromDate=09%2F10%2F2026&from_time=10
    &ToDateNice=Sep+13&ToDate=09%2F13%2F2026&to_time=18
    &promo=&id_lot=
```

Important discovery detail: without the homepage `id_visit` cookie, `find.php` **302s to `/?ref=find`** and looks date-blind. With a session cookie it returns a ~300KB reservation results page that includes:

- Lot name, internal lot id, lat/lng (`gotoMap(..., id, lat, lng, ...)`)
- Parking type and star rating
- **Window total** for the requested dates (e.g. `$82.08 total`) plus a per-day rate table

We parse those listing blocks and store CAP quotes as `price_basis=window_total`. A legacy fallback still understands the static `/lax` marketing page JS embeds (`daily_from` teaser rates) if a find.php page is unavailable.

CAP still exposes **no street address** in either HTML form.

### Alternatives evaluated (not used)

These additional sources were probed and rejected because it couldn't run a live fetch without pasting short-lived browser credentials — which also makes the pipeline non-reproducible.

| Source                                                                          | What I found                                                                                                                                     | Why I skipped it                                                                                                                                                                                                                                                                                      |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **cheapestairportparking.com** (`/cap-search/v1/public/airport-parking/search`) | Clean JSON search with check-in/out, lat/lng, airport code                                                                                       | Cloudflare-gated. Needs a fresh `cf_clearance` cookie tied to browser fingerprint + IP; expires in minutes and cannot be minted from Python/`requests`.                                                                                                                                               |
| **airportparking.com** (`/search?…&token=…`)                                    | HTML page with embedded lot JSON (name, address, coords, window totals)                                                                          | Search `token` is a **server-registered session**, not a client UUID. Self-generated UUIDs return an empty body. A borrowed token also **ignores new date params** and replays the window it was minted for — so pasting once still gives wrong data for other dates.                                 |
| **The Parking Spot** (`coreagent.tpsparking.net/api/inventory/parking`)         | Solid JSON: facilities with address/lat/lng and `payNowCheckoutPrice` window totals; `/api/airports` maps IATA → `airportID` (LAX=`1`, ORD=`22`) | Requires a `Bearer` agent key (`Couldn't find agent` without a valid one). Key is not mintable from code (site is CF-blocked); hardcoding a scraped key is fragile if it rotates. Catalog is also **operator-owned only** (~2 lots at LAX, 1 at ORD), so matching value as a 4th provider is minimal. |

Selection rule used here: a provider must be callable unauthenticated (or mint its own session in code, like CAP’s homepage → `id_visit` → `find.php` flow) so `python -m ocra_parking.cli run --force` works with no DevTools pasting. Committed `data/raw/` + `--offline` covers demos when live APIs rate-limit.

## Matching algorithm

```
block by airport → cross-provider candidates (≤1000m OR strong name hit)
  → score (geo, name, address, brand)
  → decision bands
  → union-find cluster (≤1 facility per provider per group)
```

### Field scores (each ∈ [0,1])

| Signal  | Weight | Method                                                     |
| ------- | ------ | ---------------------------------------------------------- |
| geo     | 0.35   | `1 - min(d, 800)/800` (haversine meters)                   |
| name    | 0.30   | RapidFuzz token-set ratio on canonicalized names           |
| address | 0.25   | House-number equality + street token Jaccard               |
| brand   | 0.10   | Curated alias table (WallyPark, QuikPark, hotel chains, …) |

Weights are **renormalized over present fields**, so a missing CAP address does not silently tank an otherwise strong geo+name+brand match.

Name canonicalization: lowercase, strip accents/punctuation, expand abbreviations (`blvd`→`boulevard`, `intl`→`international`, …), drop noise tokens (`parking`, `lot`, `garage`, `self`, `valet`, `airport`, the IATA code).

House numbers are extracted from **both** address and name fields — SpotHero often names lots after their street address (`5757 West Century Boulevard Parking`), and CAP names like `105 Airport Parking` embed numbers with no separate address.

### Decision bands & overrides

- `≥ 0.82` → match
- `0.62–0.82` → review (exported in `match_pairs.csv`)
- `< 0.62` → reject

Overrides:

- Same house number + same street (+ close geo) → force match
- Different house numbers on the same street / numbered name siblings (`105` vs `405 Airport Parking`) → force reject

Clustering uses union-find on accepted pairs, then enforces **one facility per provider**. SpotHero frequently lists multiple products for one garage (covered vs uncovered); on collision we keep the strongest member and flag siblings.

## Results snapshot (LAX + ORD, Sep 10–13 2026 window)

From the committed offline run:

- **174** facilities (SpotHero 86, CAP 64, ParkWhiz 24)
- **135** match pairs / **29** review / **1711** reject
- **32** match groups (**19** with all three providers)

Examples of clear multi-provider overlaps recovered: QuikPark, WallyPark, PreFlight (ORD), Joe's Airport Parking, Fox Parking, and several hotel park-and-fly lots. CAP window totals now sit in the same ballpark as SpotHero/ParkWhiz (e.g. QuikPark LAX ≈ $78–$111 for the Sep 10–13 window).

## Limitations & edge cases

1. **Price comparability** — SpotHero, ParkWhiz, and CAP `find.php` all expose window totals, but fee composition still differs (service fees, taxes, promo strike-throughs). Treat side-by-side USD as approximate.
2. **CAP session requirement** — `find.php` redirects home unless an `id_visit` cookie was established on the homepage first; CAP also rate-limits aggressive clients.
3. **CAP has no street addresses** — matching leans on coordinates + brand/name.
4. **Entrance vs centroid drift** — ParkWhiz uses entrance coords; others may use lot centroids. The 1000 m candidate gate and 800 m geo soft-cap absorb typical drift.
5. **Hotel park-sleep-fly** — many “lots” are hotel properties with parking products; names vary (`Embassy Suites South LAX` vs `Embassy Suites LAX South`). Brand + geo usually still connect them.
6. **Sub-products** — SpotHero splits one garage into covered/uncovered/valet SKUs. Clustering collapses to one per provider and flags collisions.
7. **False-positive risk near dense airport strips** — adjacent lots on Century Blvd can score well on geo alone; numbered-lot overrides and address penalties mitigate the worst cases (`105` vs `405`), but review-band pairs should be manually inspected.
8. **Rate limits** — SpotHero and CAP can return HTTP 429 under repeated probing. Prefer `--offline` with committed `data/raw` for demos/tests.
9. **Scale** — candidate generation is O(n²) within an airport (~100 lots → fine). For city-scale catalogs, add geohash blocking or move scoring into Postgres (`earthdistance` / `pg_trgm`).

## Tests

```bash
python -m pytest -q
```

Coverage includes text canonicalization, known true/false score pairs, clustering collisions, and provider parsers against fixtures in `tests/fixtures/`.

## Project layout

```
src/ocra_parking/
  cli.py                 # fetch / match / export / run
  airports.py            # IATA registry (venue ids, timezones, CAP slugs)
  models.py
  providers/             # SpotHero, ParkWhiz, Cheap Airport Parking
  normalize/             # text + geo helpers
  matching/              # candidates, score, cluster
  storage/               # sqlite + CSV/JSON export
data/raw/                # raw payload snapshots
data/exports/            # deliverable datasets
tests/
AI_USAGE.md
```

## Assumptions

- Target airports for the deliverable are LAX and ORD; SEA/ATL/DEN remain in the registry for easy extension.
- Default search window is `2026-09-10T10:00` → `2026-09-13T18:00` local airport time.
- Chosen providers need **no API keys / manual cookies / tokens** from the reviewer. CAP mints its own `id_visit` session in code; SpotHero and ParkWhiz are public JSON. (See “Alternatives evaluated” for sources that failed this bar.)
- Provider APIs are treated as public/unauthenticated for this exercise; production use would need official partner credentials and ToS review.
