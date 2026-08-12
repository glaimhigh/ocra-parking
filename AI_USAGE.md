# AI Usage Summary

This solution was built with Cursor as a coding assistant. I used AI for speed on boilerplate and first-pass typing; the architecture, provider discovery, and matching design decisions were mine.

## What I decided (human)

- **Pipeline & package shape** — fetch → normalize → SQLite → match → export; separate `providers` / `normalize` / `matching` / `storage` packages; CLI as the only interface.
- **Matching approach** — block by airport, geo + name candidate gate, weighted multi-signal score (geo / name / address / brand) with renormalization for missing fields, match/review/reject bands, then union-find clustering with one facility per provider.
- **Weights, thresholds, and overrides** — tuned against real LAX/ORD inventory (e.g. force-match on same house+street; force-reject numbered siblings like `105` vs `405 Airport Parking`; SpotHero SKU collision handling).
- **Provider strategy** — stick to SpotHero, ParkWhiz, and Cheap Airport Parking because they run without pasted tokens/cookies; reject Cloudflare- or Bearer-gated alternatives even when their JSON looked cleaner.
- **Price honesty** — explicit `price_basis` (`window_total` vs `daily_from`) so teaser rates are never compared to window totals.
- **Reproducibility** — commit `data/raw/` snapshots and default to offline replay so a reviewer can run the pipeline without live rate limits.

## Where AI helped

- **Boilerplate** — first drafts of dataclasses, SQLite helpers, argparse wiring, and pytest skeletons that I then edited.
- **Implementation assist** — RapidFuzz / haversine helper code and repetitive parse/export plumbing once the approach was set.
- **Docs polish** — README section structure and wording passes; I wrote the discovery findings, algorithm rationale, and limitations from the work above.

## What changed after probing real APIs

These are the places where live data forced a different answer than a generic first cut:

- **ParkWhiz** — `q=airport:LAX` / coordinate search failed. Airports are venues (`GET /v4/venues/`, LAX=`12`, ORD=`5`); quotes use `q=venue_id:N`. Coordinates come from `entrances[]`, not top-level lat/lng.
- **Cheap Airport Parking** — `find.php` only returns date-aware results (including **window totals**) after a homepage visit seeds an `id_visit` cookie; without it it 302s home. Static `/lax` teaser pages remain a fallback parser only.
- **Matching edge cases** — geo-only pairs in dense airport strips and permissive name collision picks (e.g. `Top Spots in QuikPark` vs `QuikPark LAX`) needed the override and tie-break rules above; those came from inspecting exports, not from the first scorer draft.
- **Ops** — offline cache replay, 429 retries with backoff, and Windows `tzdata` so the reviewer path stays reliable.

## Bottom line

AI sped up typing and scaffolding. The submission’s substance — which APIs to trust, how to normalize messy parking data, and how to match lots without shared IDs — is from hands-on discovery and iteration on LAX and ORD responses.
