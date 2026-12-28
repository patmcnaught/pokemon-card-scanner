# Architecture

## Hosts

- **Windows PC (scanner host):** fi-7160 over USB, PaperStream IP TWAIN driver, `windows-scanner/scan_server.py`. Run manually; nothing autostarts and it uses no GPU.
- **Sol (Mac Studio, application host):** FastAPI app plus React UI, SQLite on local SSD, local Ollama inference, all background processing.
- **NAS:** planned for durable image copies and backups. SQLite stays on Sol's SSD.

## Data flow

```
 fi-7160 ADF (duplex)
      |  TWAIN, one page at a time
      v
 Windows scan_server.py ── BatchWriter ──> <SCAN_OUTPUT_DIR>/batch-YYYYMMDD-HHMMSS/
      |                                        pages + manifest.json (sheet, side, sha256)
      |  HTTP (X-Scanner-Token), read-only batch/file endpoints
      v
 Sol  scan_transfer.py: pull finished batches, verify sha256, resume,
      stage in .incoming/, rename into place when complete
      |
      v
 pairing.py: manifest -> pairs keyed by sheet; uncertain -> quarantine table
      |
      v
 ingest.py: one Card per physical sheet (front path, back path, pair status)
      |
      v
 identification: local Ollama vision (qwen4) -> catalog match (TCGCSV)
      |            [Claude only if CLOUD_AI_ENABLED=true and local is low confidence]
      v
 review + pricing (UI) -> explicit approval per card
      |
      v
 POST /api/ebay/sessions/{id}/publish (selected ids, confirm, environment)
      -> publish_guard re-check -> per-card resumable state machine
      -> eBay Media API (front, back) -> inventory item -> offer (reuse by SKU)
      -> publish; every call in external_ops
      GET .../events streams progress only
```

## Key modules

| Module | Role |
|---|---|
| `windows-scanner/batch_writer.py` | Per-page atomic writes, manifest v1, side assignment (driver side if available, else duplex order) |
| `windows-scanner/scan_server.py` | TWAIN acquisition job, token auth, batch endpoints |
| `app/services/scan_transfer.py` | Verified, resumable pull to Sol |
| `app/services/pairing.py` | Manifest, filename and validated alternating pairing; quarantine rules |
| `app/services/ingest.py` | Folder to Card records; back lookup for single-front queue sessions |
| `app/services/local_vision.py` | Ollama vision provider: JSON schema, validation, retries, concurrency cap, versioned `source` |
| `app/services/publish_guard.py` | Single eligibility check for approval and publishing |
| `app/services/ebay_listing.py` | Publish state machine, reconcile, reprice, end |
| `app/services/database.py` | SQLite: cards (front and back, pairing, approval), quarantine, external_ops; backup before migration |

## Invariants

1. One Card per physical sheet. Front and back are stored together on the card and never re-derived from position.
2. A missing, duplicate, blank, corrupt or unexpected image only affects its own sheet, which is quarantined. Tested with random deletions.
3. Original scans are never moved or modified by the app.
4. Nothing reaches eBay without: explicit selection, explicit approval after the last edit, a confirmation flag, a matching environment, and (for production) `EBAY_ALLOW_PRODUCTION=true`.
5. A publish whose outcome is unknown leaves the card in `publishing`, which blocks re-publishing until it is reconciled.

## Not built yet

Persistent job queue, inventory locations and labels, pricing engine, orders sync, auth on the main app, AI provider dashboard. See ROADMAP.md.
