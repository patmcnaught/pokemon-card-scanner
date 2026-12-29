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

## Invariants

1. One Card per physical sheet. Front and back are stored together on the card and never re-derived from position.
2. With driver sheet numbers, a missing, duplicate, blank or corrupt image only affects its own sheet. Without them, the first anomaly quarantines the rest of the batch. Nothing mispaired is ever marked certain (random-drop tests); one documented limit (DECISIONS.md).
3. Original scans are never moved or modified by the app.
4. Nothing reaches eBay without: explicit selection, explicit approval after the last edit, a confirmation flag, a matching environment, and (for production) `EBAY_ALLOW_PRODUCTION=true`.
5. A publish whose outcome is unknown leaves the card in `publishing`, which blocks re-publishing until it is reconciled.

## Not built yet

Review UI for the new endpoints, condition assessment, orders and sold sync, auth on the main app, AI provider dashboard. See ROADMAP.md.
