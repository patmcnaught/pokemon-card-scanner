# Project Status

Last updated: 2026-12-28 (sol). Branch `dev/sol-phase0-1`.

## Summary

Phase 0 (discovery and baseline) is done, and the first Phase 1 milestone is in place: duplex scan batches with a manifest, verified transfer to Sol, front/back pairing with quarantine, and safe, explicit eBay publishing. All of it is tested on synthetic fixtures. Nothing has been run on the physical scanner or against eBay (sandbox or production).

Baseline found at `763219f`: the app could not start on Sol (a hard dependency on a CUDA recognizer that cannot install), and every card read crashed (`sqlite3.Row.get`). Publishing could be triggered by opening a GET stream, and it published every matched card in a session.

## Functionality audit (state at 763219f, then what this branch changed)

| Area | At 763219f | This branch |
|---|---|---|
| App starts on Apple Silicon | Broken: `card_recognizer` imported at module top; it pins pillow 9.5 (no py3.12 arm64 wheel) and pulls torch plus about 160 packages | Fixed: optional lazy import, `requirements-recognizer.txt` |
| requirements.txt | Broken: missing opencv, numpy, watchfiles | Fixed |
| Reading cards from SQLite | Broken: `sqlite3.Row` has no `.get()`; every `get_card`/`get_session` raised | Fixed, tested |
| Windows TWAIN scanning | Partially implemented: duplex never enabled, every page named `-front`, all pages buffered in memory until the end, output in system TEMP, no auth, scan started by GET `/scan/stream` | Rewritten: duplex, 300/600 DPI, per-page atomic writes plus manifest, token auth, POST only, cancel. Implemented but unverified on hardware |
| Front/back pairing | Missing: backs ignored by watcher and session import (`-back` filtered out); Card had one image | Implemented and verified on fixtures (manifest, filename, opt-in validated alternating, quarantine) |
| Transfer Windows to Sol | Partially implemented: base64 in one HTTP response, or NAS folder | Implemented and verified on fixtures: resumable sha256-verified pull |
| Folder watcher (NAS) | Partially implemented: queues fronts only | Partially implemented: queue sessions now look up each front's back via pairing; batch-level ingest is still to do |
| Original image preservation | Broken: confirming a card moved the original into `processed/`, and the new path was never saved (DB pointed at a missing file) | Fixed: originals are never moved |
| Identification | Broken on Sol: Claude only if a key is set, otherwise the uninstallable recognizer | Local Ollama vision first (qwen4, measured), Claude only with `CLOUD_AI_ENABLED=true` for low-confidence cards |
| TCGCSV catalog and matching | Implemented but unverified on Sol (catalog not downloaded here) | Unchanged |
| Centering (OpenCV) | Implemented but unverified | Unchanged |
| Perceptual-hash identification cache | Implemented but unverified; can auto-identify a lookalike card with no confidence check | Unchanged; noted risk |
| eBay OAuth | Implemented but unverified; in-memory state; callback page shows refresh token | Unchanged; noted |
| eBay image upload | Broken: posts to `/sell/inventory/v1/inventory_item/image`, which is not an Inventory API method (checked against the API method list) | Media API `createImageFromFile` (implemented, unverified against sandbox) |
| eBay condition | Broken: condition `3000` with free-text descriptors | Fixed with verified IDs: `USED_VERY_GOOD`, descriptor `40001`, values 400010/400015/400016/400017; Damaged refused |
| eBay HTTP errors | Broken: `_make_request` returned error bodies as success | Raises `EbayApiError` |
| eBay repricing | Broken: `PUT /offer/{id}` with only price; updateOffer replaces the whole offer | `bulkUpdatePriceQuantity` (unverified) |
| eBay ending listings | Implemented but questionable: `deleteOffer` rather than `withdrawOffer` | Unchanged; on roadmap |
| Publish trigger | Broken and unsafe: POST `/publish` did nothing; GET `/events` published every matched, priced card in the session | POST only, explicit non-empty selection, confirm flag, environment match, production opt-in; events read-only |
| Publish approval | Missing: any matched card with a price was published | Explicit per-card approval, cleared on any listing-relevant edit |
| Publish idempotency / partial failure | Broken: retry after a partial failure created a second offer; responses matched by list index | Resumable per-card state, offer reuse by SKU, `publishing` state blocks re-publish on unknown outcome, audit table |
| Images per listing | Broken: front only | Front and back required |
| Session processing | Unsafe: opening GET `/sessions/{id}/events` runs identification; two tabs process twice | Unchanged; replaced by the job queue in milestone 2 |
| Auth and network exposure | Missing: no auth, binds 0.0.0.0, CORS for Vite dev only | Scanner service has token auth; main app still has none (roadmap) |
| Inventory locations, SKU scheme, labels | Missing | Roadmap |
| Pricing engine, fees, lots | Missing (percent of TCGplayer market only) | Fee estimate on the confirmation screen (configurable, unverified rates) |
| Orders and sold sync | Missing | Roadmap |
| SANE scanner support | Obsolete | Left in place, unused |
| BRIEF.md, PROGRESS.md | Obsolete (describe an earlier design on another host) | Marked historical |
| Tests | Missing (none) | 59 tests, all synthetic or mocked |

## Risks needing Patrick's attention

1. The GitHub repository is public. BRIEF.md (already pushed) contains a Tailscale IP and host names. Nothing secret was found, but scans, databases and `.env` must never be committed. Consider making the repo private.
2. eBay calls have never run against sandbox. The Media API host, path and field name, `bulkUpdatePriceQuantity`, and the 25-item bulk limit come from documentation and memory and are not verified.
3. The TWAIN code has not run on the fi-7160 from this revision. The pytwain calls are unchanged from the old code plus duplex and DPI.
4. Fujitsu media handling for trading cards (thickness, size, ultrasonic double-feed behaviour) has not been verified against the manufacturer's specification yet.

## Next

See ROADMAP.md. Next milestone: persistent job queue and batch-level ingest, catalog matching with name plus number cross-check, then first physical test with 25 expendable cards.
