# Test Results

Labels: **simulated** = synthetic images, mocked eBay or Ollama, TestClient. **real** = actually ran on Sol against real software. **physical** = real scanner or real eBay. No physical tests have been run yet.

## 2026-12-28, branch dev/sol-phase0-1

Command: `.venv/bin/python -m pytest -q` (Python 3.12 venv on Sol). Result: **59 passed**.

| File | Tests | Kind | Covers |
|---|---|---|---|
| tests/test_smoke.py | 2 | simulated | app imports without torch/recognizer; lifespan does not build the Claude client unless `CLOUD_AI_ENABLED=true` |
| tests/test_pairing.py | 27 | simulated | complete batch (25 cards, 50 images); missing back, missing front, missing image mid-batch without shifting; checksum mismatch (interrupted transfer); duplicate page; blank page; corrupt image; unlisted file; interrupted scan (jam) with last front only; unreadable manifest; 8 random-deletion runs (no pair spans two sheets, every image accounted for); driver-reported back without front; batch folder never reused; manifest current after each page; filename pairing; legacy all-front output quarantined by default; validated alternating pairing; alternating stops at a shifted sequence; odd count |
| tests/test_publish_safety.py | 18 | simulated | GET events never publishes; missing or empty selection; confirm=false; environment mismatch; production without opt-in; unapproved card blocks whole request; only selected cards published, front and back uploaded; repeat publish refused; browser refresh replays without republishing; partial offer failure then retry reuses offer and does not re-upload; publish timeout leaves card blocked; edit and bulk update clear approval; approval refuses unpaired, uncertain (unless verified) and foreign cards; Damaged refused; preview makes no eBay calls; verified condition IDs; eBay client raises on HTTP 400 |
| tests/test_scan_transfer.py | 8 | simulated (both real FastAPI apps, no TWAIN) | pull and pair a complete batch; batch still scanning not pulled; wrong token; interrupted transfer resumes with only the missing file and nothing half-visible; file altered on server fails checksum; server serves only manifest files; scan without TWAIN reports error and releases lock; server refuses without a configured token |
| tests/test_local_vision.py | 5 | simulated | schema in request, think off, versioned source; invalid JSON retried then error; retry recovers; illegible is low confidence; upside-down re-read |

## Real runs on Sol

- **Server boot and import (real):** uvicorn on 127.0.0.1:9100 with a scratch DB; imported a synthetic 25-card manifest batch with one back deleted: 24 cards paired in scan order, sheet 12 quarantined with reason "missing file"; approval of an unidentified card refused; publish refused (eBay not configured); events stream returned `idle`. Startup log: cloud AI disabled, local vision healthy.
- **Local vision (real model, catalog photos):** qwen4 names 12/12, numbers 10/12 after normalization, 2.3 s mean. Details in LOCAL_AI.md.
- **Frontend:** `npm ci && npm run build` passes. `npm run lint`: 1 error left, pre-existing unused variable in App.tsx (was 4 errors; the 3 `any` errors in EbayPublishPanel were removed). UI not yet screenshot-checked.

## Not tested

- fi-7160 TWAIN acquisition (pytwain calls, duplex enable, page order) on Windows.
- Any eBay endpoint (sandbox or production): Media API upload, bulk calls, publish, reprice, end, OAuth.
- TCGCSV catalog download and matching on Sol (catalog not present yet).
- Network outage between real hosts, NAS, restart during processing (no job queue yet).
