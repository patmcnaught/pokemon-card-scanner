# Validation Handoff

## 1. Branch
`dev/sol-phase0-1` (from `master` at `763219f`). Not merged; merging needs Patrick's approval.

## 2. Commits
- `3c2a42a` optional recognizer, requirements, test scaffold
- `2492f32` pairing, batch writer, DB fixes
- `307cb0f` publishing safeguards and eBay client fixes
- `592a30e` scanner, transfer, local vision, approval UI
- the commit that adds this file: documentation

## 3. Phase
Phase 0 (discovery and baseline) complete. Phase 1 first milestone (pairing, transfer, safe publishing) complete on synthetic fixtures.

## 4. Summary of changes
See CHANGELOG.md and the audit table in PROJECT_STATUS.md. In short: the app starts on Apple Silicon; card reads no longer crash; duplex batches carry a per-page manifest; Sol pulls them with sha256 verification; fronts and backs are paired by sheet with quarantine for anything uncertain; publishing requires POST with explicit selection, per-card approval, confirmation and matching environment; GET streams are read-only; local Ollama vision replaces Claude as default.

## 5. Files modified
New: `app/services/{pairing,ingest,publish_guard,scan_transfer,local_vision}.py`, `windows-scanner/batch_writer.py`, `tests/*`, `pytest.ini`, `requirements-{dev,recognizer}.txt`, project docs.
Changed: `app/main.py`, `app/models/{card,ebay}.py`, `app/routers/{ebay,sessions,images,collection,scanner}.py`, `app/services/{database,ebay_client,ebay_listing,ebay_mapping,identifier,scanner}.py`, `windows-scanner/scan_server.py`, `web/src/{api.ts,types.ts,components/EbayPublishPanel.tsx}`, `requirements.txt`, `.env.example`, READMEs.

## 6. Architecture decisions
DECISIONS.md (2026-12-28 entries).

## 7. New dependencies
Runtime: `opencv-python-headless`, `numpy`, `watchfiles` (already imported by the code, previously missing). Dev: `pytest`, `pytest-asyncio`. Removed from default install: `torch`, `torchvision`, `pokemon-card-recognizer`.

## 8. Database migrations
Additive only, run at startup, with an automatic backup (`scanner.db.bak-<timestamp>`) when columns are missing. New `cards` columns: `back_filename`, `back_path`, `pair_status`, `pair_method`, `approved`. New tables: `quarantine`, `external_ops`. `update_card` now also persists `path`. No existing production DB was found on Sol, so no real migration has run.

## 9. Tests executed
`.venv/bin/python -m pytest -q`; real server boot and import on Sol; qwen4 reading 12 card images; `npm run build`, `npm run lint`.

## 10. Actual results
59 passed. Real boot: 24 of 25 synthetic cards paired, 1 quarantined, order preserved. qwen4: names 12/12, numbers 10/12 normalized. Frontend builds; 1 pre-existing lint error. Details: TEST_RESULTS.md.

## 11. Known limitations
- No physical scanner or eBay test. TWAIN calls unverified; driver page side not read (side comes from duplex order).
- Processing still starts when `GET /sessions/{id}/events` is opened (internal only; replaced in M2).
- No auth on the main app.
- Catalog not downloaded on Sol; identification to catalog match not exercised end to end.
- Fee rates are assumptions.

## 12. Unresolved issues
- Media API host/path/field, `bulkUpdatePriceQuantity` payload, bulk limit of 25, publishOffer repeat behaviour: unverified.
- `end_listing` uses deleteOffer; withdrawOffer is likely correct.
- OAuth callback HTML shows the refresh token in the browser; OAuth state is in memory.
- Perceptual-hash cache auto-identifies lookalikes without a confidence check.
- Dead legacy methods in `app/services/scanner.py` (`scan_batch`, `scan_batch_streaming`) call removed Windows endpoints.
- Open question for Patrick: may local worker agents run their generated code in a sandbox for this repo (see DECISIONS.md)?

## 13. Security considerations
Repository is public. Scanner service requires a shared token and refuses to start without one; file serving is limited to manifest-listed names. eBay production needs `EBAY_ALLOW_PRODUCTION=true`. Cloud AI off by default; no card images leave Sol unless enabled. Main app unauthenticated (roadmap).

## 14. Data integrity considerations
Originals never moved or modified. Pairing keyed by sheet; uncertain images quarantined, never guessed. Transfers sha256-verified and staged. Unknown publish outcomes leave cards blocked from re-publishing. All eBay calls audited in `external_ops`.

## 15. External integrations requiring testing
fi-7160 via PaperStream TWAIN (duplex enable, page order, multifeed and jam errors, cancel); eBay sandbox (OAuth refresh, Media API upload, bulk inventory, offers, publish, reprice, end); TCGCSV catalog refresh.

## 16. Independent validation instructions
```bash
git fetch origin && git checkout dev/sol-phase0-1
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest -q                      # expect 59 passed
(cd web && npm ci && npm run build)
```
Review focus:
1. `app/services/pairing.py`: try to construct a folder where a pair spans two sheets or an image is neither paired nor quarantined.
2. `app/routers/ebay.py` and `app/services/ebay_listing.py`: try to reach any eBay client call without POST, selection, approval, confirm and environment match; try to publish a card twice.
3. `app/routers/{sessions,collection}.py` and `database.bulk_update_cards`: any path that changes price, condition or identity without clearing `approved`.
4. `windows-scanner/scan_server.py`: TWAIN usage against pytwain's actual API; path traversal on file endpoints.
5. Check the eBay facts listed in section 12 against current documentation.

## 17. Recommended next steps
ROADMAP.md M2: persistent job queue, batch ingest, catalog download and name plus number cross-check, quarantine review UI. Then M3: physical test with 25 expendable cards.
