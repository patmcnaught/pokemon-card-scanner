# Changelog

## Unreleased (branch dev/sol-phase0-1)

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
