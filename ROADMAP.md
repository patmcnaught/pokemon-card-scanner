# Roadmap

Ordered by what blocks a safe end-to-end run on real cards. Each milestone ends with tests, a VALIDATION_HANDOFF.md update and a push.

## M1 (done on this branch): baseline, pairing, safe publishing
App starts on Sol; DB read crash fixed; manifest-based duplex batches; verified transfer; pairing with quarantine; explicit, approved, selected-card publishing; local vision provider; cloud off by default.

## M2 (done on this branch): walk-away pipeline
Persistent queue, batch ingest, drop-safe duplex pairing with visual verification, driver metadata, catalog index and local identification (OCR first), inventory slots and SKUs, pricing, local drafts, Windows install/diagnostic package, 133-card benchmark.

## M3: physical acceptance test and calibration (needs Patrick, the gaming PC and Codex)
WINDOWS_HANDOFF.md: diagnostics, feed test, 25-card sticker test, restart and interruption tests. Then calibrate: sheet source, DUPLEX_FIRST_SIDE, classifier thresholds, geometry convention, stack size; rerun the identification benchmark on verified real scans.

## M4: review UI
Exception-first queue (review, quarantine, missing scans), condition entry, variant choice from ranked candidates, draft preview, approval in bulk, queue dashboard, label printing.

## M5: pricing refinement
Price sources with timestamps and confidence; strategies (quick, balanced, max); net proceeds with configurable fees, shipping and supplies; individual vs lot vs bulk recommendation; verify current eBay fees.

## M6: eBay sandbox validation and remaining eBay work
Run the publish flow against sandbox with a test account; verify Media API, bulk limits, publish idempotency; switch ending to withdrawOffer; order and sold sync; reconciliation job.

## M7: condition assessment
Front and back defect detection as estimates, required review for high value or uncertainty, mapping to eBay descriptors.

## M8: dashboard and UI
Navigation per the brief, exception-first review with keyboard shortcuts, AI provider dashboard, reports.

## Cross-cutting, scheduled into M2/M4
App authentication and LAN-only binding; NAS image backup; structured logging; backup and restore procedure.
