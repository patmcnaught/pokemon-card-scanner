# Architecture

## Hosts

- **Windows PC (scanner host):** fi-7160 over USB, PaperStream IP TWAIN driver, `windows-scanner/scan_server.py`. Run manually; nothing autostarts and it uses no GPU.
- **Sol (Mac Studio, application host):** FastAPI app plus React UI, SQLite on local SSD, local Ollama inference, all background processing.
- **NAS:** planned for durable image copies and backups. SQLite stays on Sol's SSD.

## Data flow

```
 fi-7160 ADF (duplex)
   | pytwain event loop (MSG_XFERREADY), one page at a time
   v
 Windows scan_server.py -> BatchWriter -> <SCAN_OUTPUT_DIR>/batch-.../ pages + manifest.json v2
   |   per page: sheet (driver document number, else duplex order), side, sha256, raw driver metadata
   |   HTTP, X-Scanner-Token, read-only batch/file endpoints
   v
 Sol job queue (SQLite, data/scanner.db)
   transfer  -> pull finished batches, verify sha256, stage, rename into data/scans/
   ingest    -> pairing.py (visual front/back check, cascade on anomaly)
                one card record per physical sheet; inventory slot + SKU in feed order
   identify  -> recognizer.py (milestone 3):
                A  recognition crop (deskewed, high resolution; originals/listing photos untouched)
                B  Apple Vision OCR: full image, then region passes (bottom strip, corners, title)
                   with CLAHE/sharpen/invert variants; OCR confusion handling; Japanese pass
                C  candidates: number + total (+ language); one-digit corrections; fuzzy name (+ HP)
                D  visual: Apple feature print + SIFT vs TCGplayer references and confirmed scans
                E  qwen4 constrained choice; escalation to qwen3-vl:32b when not accepted
                F  calibrated gates -> matched (exact product) | needs printing/finish | review
   price     -> eBay price from TCGplayer reference, fees/shipping/supplies -> individual | lot | bulk
   draft     -> local eBay listing draft (no eBay call)
   backup    -> NAS copy, sha256-verified, retried while NAS is offline
   |
   v
 review (condition, variant, approval) -> POST publish (selected, approved, confirmed, environment)
   -> eBay Media API (front, back) -> inventory item -> offer -> publish ; withdrawOffer to end
```

## Key modules

| Module | Role |
|---|---|
| `windows-scanner/batch_writer.py` | Per-page atomic writes, manifest v2: sheet from driver document number, else duplex order; raw driver metadata |
| `windows-scanner/scan_server.py` | TWAIN acquisition job, token auth, batch endpoints |
| `app/services/scan_transfer.py` | Verified, resumable pull to Sol |
| `app/services/pairing.py` | Manifest pairing with visual verification and anomaly cascade; legacy filename/alternating modes; sheet slots |
| `app/services/ingest.py` | Folder to Card records; back lookup for single-front queue sessions |
| `app/services/local_vision.py` | Ollama vision provider: JSON schema, validation, retries, concurrency cap, versioned `source` |
| `app/services/publish_guard.py` | Single eligibility check for approval and publishing |
| `app/services/ebay_listing.py` | Publish state machine, reconcile, reprice, end |
| `app/services/database.py` | SQLite: cards (front and back, pairing, approval, inventory slot, details JSON), quarantine, external_ops, settings, pricing_history; backup before migration |
| `app/services/card_visual.py` | Card crop, front/back features, back library, geometry |
| `app/services/catalog_index.py` | SQLite index over TCGCSV (English + Japanese, per-printing prices) |
| `app/services/ocr.py`, `identify_pipeline.py`, `jp_names.py` | OCR, reading helpers, milestone 2 pipeline (kept for comparison), Japanese species names |
| `app/services/recognizer.py` | Multi-stage recognizer with replayable acceptance gates (milestone 3) |
| `app/services/visual_match.py` | Feature print / SIFT / pHash against candidate references |
| `app/services/corrections.py` | Corrections, confirmed-reference library, regression export |
| `app/services/inventory.py` | Atomic slot allocation, SKUs, labels |
| `app/services/jobs.py`, `processing.py` | Persistent queue and stage handlers |
| `app/services/pricing.py`, `listing_draft.py` | Liquidation pricing, local drafts |
| `windows-scanner/twain_ext.py`, `fake_twain.py`, `diagnose.py` | Driver metadata, simulated driver, diagnostics |
| `app/services/collection_profile.py` | Owner-confirmed candidate exclusions (World Championship Deck), persisted, reversible (M4) |
| `app/services/id_metrics.py` | One definition of identification and workflow levels for benchmarks, dashboard and review (M4) |
| `app/services/review.py` | Review queues, economic priority, per-card questions, undoable actions, stale listing invalidation, sessions, effort metrics, deferred finish (M4) |
| `app/routers/review.py` | Review API, card and catalog images, catalog search, second pass, supplemental photos (M4) |
| `app/routers/workspace.py` | Dashboard, AI status, settings (mode, profile, economics, storage), inventory search/move/remove (M4) |
| `web/src/m4/` | React workspace: Dashboard, Review, Inventory, Settings; legacy scanning views lazy-loaded (M4) |
| `scripts/demo_fixtures.py`, `scripts/ui_check.py` | Synthetic demo inventory; browser workflow checks and screenshots (M4) |

## Invariants

1. One Card per physical sheet. Front and back are stored together on the card and never re-derived from position.
2. With driver sheet numbers, a missing, duplicate, blank or corrupt image only affects its own sheet. Without them, the first anomaly quarantines the rest of the batch. Nothing mispaired is ever marked certain (random-drop tests); one documented limit (DECISIONS.md).
3. Original scans are never moved or modified by the app.
4. Nothing reaches eBay without: explicit selection, explicit approval after the last edit, a confirmation flag, a matching environment, and (for production) `EBAY_ALLOW_PRODUCTION=true`.
5. A publish whose outcome is unknown leaves the card in `publishing`, which blocks re-publishing until it is reconciled.
6. Identification confirmation never sets publishing approval. Any change to identity, printing or condition clears the suggested price, the draft and approval (M4).
7. A collection-profile exclusion removes candidates but never counts as evidence for the remaining ones (M4).
8. Re-identification and second passes never overwrite a human-confirmed identity and never create inventory records (M4).
9. The SKU and inventory UUID are permanent; slots are never reused (M4).
10. Image derivatives per side (physical test 2): `original_*` (the immutable scan), recognition crop (recognizer derivative; may be perspective-corrected and trimmed), `condition_*` (lossless PNG) and `listing_*` (JPEG) showing the whole card with up to 4 mm of real scanner background as a pure pixel crop (no warp, trim, padding, retouching or streak removal), and `thumb_*`. Customer images are cropped only with a valid scan DPI and a validated card outline; otherwise they are the original scan. Crop decisions and margins are stored in `details.derivatives.crop`.
12. An anniversary logo detected on the card (app/services/stamps.py, private templates) is required to accept an anniversary printing over a same-artwork original, and blocks accepting a non-anniversary product; a missing logo never accepts an original (physical test 3).
11. The scan DPI comes from the manifest, is validated (150 to 1200, consistent with the image size) and is used by pairing, recognition and derivatives; invalid or missing DPI takes the conservative path (physical test 2).

## Not built yet

Automatic condition assessment, orders and sold sync from eBay, user accounts on the main app (a LAN-only access guard and optional APP_TOKEN exist), camera capture integration beyond photo upload. See ROADMAP.md.
