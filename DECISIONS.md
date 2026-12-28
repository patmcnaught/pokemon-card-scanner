# Decisions

## 2026-12-28: Make pokemon-card-recognizer optional
Why: it pins pillow==9.5.0 (no Python 3.12 arm64 wheel, source build fails) and pulls torch, Jupyter and about 160 packages. The app could not start on Sol. Local Ollama vision reads names reliably (LOCAL_AI.md).
Rejected: pinning Python 3.10 or building Pillow 9.5 from source (fragile, old Pillow); keeping it required.

## 2026-12-28: Pair by scanner sheet via a manifest, quarantine otherwise
Why: position-based pairing shifts every later card after one missing image. The scan service writes sheet, side and sha256 per page as it is acquired, so pairs are keyed by sheet.
Rejected: alternating filenames as the default (the brief forbids it unvalidated); trusting TWAIN duplex order without recording it.
Alternating pairing stays available only as opt-in for legacy folders, validated by card-back similarity, and stops at the first inconsistency.

## 2026-12-28: Sol pulls batches from the Windows PC over HTTP
Why: the Windows folder is the buffer during outages, sha256 check makes transfer verifiable and resumable, no NAS dependency for scanning.
Rejected: SMB/NAS drop folder as the primary path (no completeness signal; partial files visible); base64 in one HTTP response (the old design; memory-bound, lost on disconnect).

## 2026-12-28: Publishing only via POST with explicit selection, approval and confirmation
Why: the old GET stream published entire sessions. Approval is stored per card and cleared whenever listing data changes.
Rejected: approval per session (too coarse); keeping SSE-triggered publishing with a confirm parameter (GET must not have side effects).

## 2026-12-28: Local vision first, cloud strictly opt-in
Why: cost and privacy. qwen4 (already installed, vision capable) read 12/12 names at 2.3 s per card. Claude runs only with `CLOUD_AI_ENABLED=true` and only for low-confidence local results.
Rejected: Claude as primary (old default, per-card cost); new model downloads before measuring the installed ones.

## 2026-12-28: The model reads text; the catalog decides the set
Why: qwen4's `set_code` reading is unreliable (returns regulation marks), while name and collector number are mostly right. Set and product come from the catalog lookup, and a disagreement sends the card to review.

## 2026-12-28: Lead writes M1 code directly
Why: the brief says locally generated patches are untrusted proposals and unreviewed generated code must not be executed automatically. The sol worker tooling (ai-platform `worker.sh`) runs the worker's code and tests in a sandbox, and the `~/Homelab/ai-worker` proposal service is frozen with Mars owning integration. Until Patrick says which applies to this repo, the lead writes and reviews the code itself. Open question in VALIDATION_HANDOFF.md.

## 2026-12-28: Driver sheet numbers first; duplex order only with visual verification and strict cascade
Why: a page dropped by the driver before the manifest shifts every later sheet, and misaligned sheets still look valid ([back B, front C] looks like a reversed card). TWAIN document numbers (TWEI_DOCUMENTNUMBER or DAT_IMAGELAYOUT) make each sheet independent and reveal skipped sheets. Without them, the first anomaly quarantines the rest of the batch, cards must be loaded one way (DUPLEX_FIRST_SIDE), and an odd page count or expected-count mismatch makes storage locations provisional.
Rejected: re-synchronising after an anomaly by default (available as PAIRING_AFTER_ANOMALY=resync, but uncertain pairs cannot be verified by eye because all backs look alike); trusting duplex order alone.
Known limit: losing the back of card k and the front of card k+1 is undetectable without driver numbers, an expected count or the (calibrated) geometry check. Pinned in a test.

## 2026-12-28: Local deterministic front/back classifier, not an LLM
Why: card backs are near-identical; a small structure thumbnail plus colour histogram separates them from fronts with a wide margin on synthetic data, in milliseconds. A learned back library handles Japanese and old designs and repeated fronts (bulk energy). Back artwork is not committed (public repo); templates go in data/back_templates/.

## 2026-12-28: Apple Vision OCR is the primary reader; qwen4 is the fallback and high-value cross-check
Why: measured 0.06 s per OCR pass versus about 2.3 s per qwen4 read, with comparable or better collector-number reading; OCR plus catalog logic gave most of the accuracy (53 to 61 of 133) before any model; qwen4 adds 6 more and catches disagreements on valuable cards.
Rejected: LLM-first identification (slower, still needs the catalog, worse on Japanese).

## 2026-12-28: The catalog decides identity; ambiguity resolved by economics only at low value
Why: name + number + printed total identifies most cards, but reprints, stamps, patterns and printings share them. Ties and printing ambiguity go to review unless the card is below LOW_VALUE_USD (default $2), where review time costs more than the error; such matches carry evidence "variant not ruled out". One-digit number corrections auto-match only below that value (a World Championship reprint was wrongly "corrected" above it).

## 2026-12-28: One record and one storage slot per physical sheet
Why: physical location is derived from feed order. A quarantined or skipped sheet is still a card in the box; giving it a slot keeps every later SKU pointing at the right card.

## 2026-12-28: SQLite job queue in the inventory database
Why: the workload is one machine and a few thousand jobs; SQLite with BEGIN IMMEDIATE claiming gives durability, dedupe and restart recovery with no new service.
Rejected: Redis/Celery/RQ (new infrastructure without a demonstrated need), ai-platform's queue.py (different purpose, file-based).

## 2026-12-28: eBay is the only marketplace
Patrick's scope decision. TCGplayer stays for identification and reference prices; TCGplayer CSV exports are deprecated, not deleted.
