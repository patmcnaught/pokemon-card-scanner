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
