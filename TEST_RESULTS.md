# Test Results

## 2026-12-28 (milestone 3), branch dev/sol-phase0-1

`.venv/bin/python -m pytest -q`: **163 passed** (new: tests/test_recognizer.py, tests/test_corrections.py; regression tests for every wrong automatic match found on dev, test, test2 and test3). Identification benchmarks (software-tested on Sol, simulated scans, no physical scans): see BENCHMARK_RESULTS.md. Headline held-out results: test2 (1,401 cards) 77.8% correct, 0.21% wrong; test3 (699 cards) 75.5% correct without escalation and 77.8% with escalation, 0.14% wrong.

Labels used everywhere in this repo:
- **hardware-tested**: run on the real fi-7160 or against real eBay. *Nothing is hardware-tested yet.*
- **software-tested**: real code on Sol with real software (real OCR, real catalog, real local model, real HTTP services), with simulated inputs where hardware is missing.
- **simulated**: unit/integration tests with synthetic images, fake drivers, mocked eBay/Ollama.
- **unverified**: written, not exercised.

## 2026-12-28 (second milestone), branch dev/sol-phase0-1

Command: `.venv/bin/python -m pytest -q` (Python 3.12 venv on Sol). Result: **130 passed**. Frontend: `npm run build` passes.

| File | Tests | Kind | Covers |
|---|---|---|---|
| tests/test_pairing.py | 60 | simulated | visual front/back classifier (designs, blue-tinted fronts, identical energy fronts, learned library for English, Japanese and mixed backs); clean 25-card batch; upside-down back; **pages dropped before the manifest**: single front/back at start, middle and end, multiple non-consecutive, consecutive back+front (caught by expected count and by geometry), whole sheet (provisional locations), extra duplicate page, extra blank page, reversed card, resync mode, 10 random-drop runs without driver numbers (no certain mispair) and 10 with driver numbers (no mispair at all, lost sheets exactly identified); driver numbers with gaps keep slots; files lost after the manifest do not cascade; checksum mismatch; unlisted file; jam warning; unreadable manifest; one **documented limitation** test; legacy filename and alternating modes |
| tests/test_publish_safety.py | 19 | simulated | read-only events; selection, confirm, environment and production gates; approval and its clearing; resumable publish; duplicate/timeout protection; front+back uploads; audit log; verified condition IDs; HTTP errors raise; withdrawOffer and no relisting after end |
| tests/test_pipeline_core.py | 23 | simulated | atomic slot allocation (sequential, rollover, 8 concurrent allocators, no duplicate SKU); job queue (dedupe, force, priority, backoff, failure, restart recovery, pause, cancel, transient retries); identification rules on a fixture catalog (match, wrong name, Shadowless tie, valuable printing ambiguity, low-value reprint tie, one-digit correction low vs high value, Japanese pass, EN/JP tie, high-value LLM agreement/disagreement, unknown); pricing recommendations; title limit; no unknown finish; draft requires reviewed condition |
| tests/test_processing.py | 7 | simulated (real queue, pairing and SQLite; fake identifier) | ingest to draft with order and slots (quarantined sheet keeps its slot); restart mid-processing (no duplicate ingest or slots); ingest twice; identify retry; NAS offline then back; session events read-only; tiny first batch without a back library is quarantined |
| tests/test_windows_acquire.py | 6 | simulated (real scan_server code, fake pytwain) | all pages written with driver metadata (the old loop stopped after one); driver drop isolated by document numbers; fallback to duplex order; layout sheet source; cancel keeps pages; expected_sheets recorded |
| tests/test_scan_transfer.py | 8 | simulated (both real FastAPI apps) | verified pull and pairing; scanning batch not pulled; token; resume after network drop; checksum failure; manifest-only file serving; scan error releases lock; refuses without token |
| tests/test_local_vision.py | 5 | simulated | schema request, retries, illegible, upside-down |
| tests/test_smoke.py | 2 | simulated | imports without torch; cloud AI not constructed unless enabled |

## Software-tested runs on Sol

- **End-to-end pipeline (software-tested, simulated hardware):** real `scan_server.py --simulate` fed 12 real card images (benchmark simulated scans) with synthetic backs; real Sol app started the scan via `POST /api/scanner/scan`, auto-transferred, paired, assigned SKUs PKM-B001-R01-0001..0012, identified with Apple Vision OCR + catalog + qwen4, priced and drafted. 10 s total. Result: 6 correct, 0 false positives, 6 to review (variant ties and a Japanese card that a path bug, since fixed, kept from the name table). High-value cards (Zacian V, Pikachu VMAX) were cross-checked by qwen4 automatically. No job failures.
- **Identification benchmark (software-tested):** 133 catalog images, clean and simulated scan; OCR + qwen4: 67/66 correct, 1 low-value false positive, rest uncertain. Details in LOCAL_AI.md.
- **Diagnostics (software-tested, simulated driver):** `diagnose.py --simulate --feed-test`: 17 checks pass, per-page driver metadata reported.
- **Acceptance report (software-tested):** on a simulated 10-card sticker batch with two backs deliberately swapped, the report flagged both swapped positions; single-digit stickers "1" and "9" were not read by OCR (procedure now asks for two-digit numbers; unreadable stickers are listed for a check by eye).
- **Catalog:** TCGCSV refresh (686 sets, English and Japanese) and index build (59,564 cards, 71,855 printings): real; integrity check passed after the 2026-12-28 power outage.
- **Recovery after power outage (2026-12-28):** git fsck clean; three unpushed commits and uncommitted work recovered, compiled, tested (130 passed) and pushed; benchmark results files valid; no partial downloads.

## Earlier milestone (2026-12-28, first)

59 tests and a real server boot on synthetic data; qwen4 read 12/12 names on catalog photos.

## Not tested

- fi-7160 hardware: TWAIN acquisition, PaperStream metadata, duplex order, feed reliability for cardstock, multifeed behaviour (procedure in WINDOWS_HANDOFF.md).
- Any eBay endpoint, sandbox or production (OAuth, Media API upload, bulk calls, publish, withdraw, reprice).
- Visual comparison with catalog images on real scans (disabled in benchmark due to leakage).
- qwen3.6 comparison (memory, see LOCAL_AI.md).
- Frontend for the new queue, inventory and draft endpoints (API only so far).
