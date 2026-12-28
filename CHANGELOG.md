# Changelog

## Unreleased (branch dev/sol-phase0-1)

### Second milestone (2026-12-28)
- Windows acquisition rewritten on pytwain's event loop; the old loop called methods that do not exist in pytwain 2.3.0 and could deliver at most one image per batch.
- Per-page driver metadata (document number, page side) and manifest v2; simulate mode; install/start/stop/diagnose scripts.
- Drop-safe duplex pairing with a local visual front/back classifier and learned back library.
- TCGCSV catalog (English + Japanese) indexed in SQLite; Apple Vision OCR identification with qwen4 fallback; 133-card benchmark.
- One record and storage slot per physical sheet; SKUs; labels.
- Persistent job queue: transfer, ingest, identify, price, draft, NAS backup; session event stream read-only.
- eBay: listings ended with withdrawOffer; condition must be reviewed before publishing; drafts generated locally.
- TCGplayer CSV exports deprecated (eBay only).
- Acceptance report with sticker-based pairing proof; WINDOWS_HANDOFF.md.

### First milestone

### Fixed
- App could not start without the CUDA-oriented `pokemon-card-recognizer`; now optional.
- Every card read crashed (`sqlite3.Row.get`).
- Opening the eBay progress stream published every matched card in the session; publishing now needs POST with explicit selection, approval and confirmation.
- Confirming a card moved the original scan and left the DB pointing at the old path; originals are no longer moved.
- eBay: non-existent image upload endpoint, invalid condition values, HTTP errors treated as success, repricing that replaced the whole offer, duplicate offers on retry, response matching by index.
- Windows scanner: duplex never enabled, every page labelled front, pages lost if a scan failed midway, output in TEMP, scan started by GET, no auth.

### Added
- Front/back pairing with quarantine (`app/services/pairing.py`), scan manifest writer, verified resumable transfer to Sol.
- Per-card approval, publish preview (confirmation data), reconcile endpoint, external operations audit table, automatic DB backup before migrations.
- Local Ollama vision provider; cloud AI opt-in only.
- Test suite (59 tests) and project documents.
