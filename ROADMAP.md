# Roadmap

Ordered by what blocks a safe end-to-end run on real cards. Each milestone ends with tests, a VALIDATION_HANDOFF.md update and a push.

## M1 (done on this branch): baseline, pairing, safe publishing
App starts on Sol; DB read crash fixed; manifest-based duplex batches; verified transfer; pairing with quarantine; explicit, approved, selected-card publishing; local vision provider; cloud off by default.

## M2: processing pipeline you can walk away from
- Persistent SQLite job queue (no new infrastructure): durable states, retries with backoff, restart recovery, pause and cancel, one job per card per stage, concurrency setting for Ollama.
- Replace processing-on-GET (`/sessions/{id}/events`) with queue jobs; the stream becomes read-only.
- Batch-level ingest: transfer, pair, create cards automatically when a batch finishes (watcher and `/scanner/transfer`).
- Download the TCGCSV catalog on Sol; matching by normalized collector number plus printed total plus name, ranked candidates, and the local reading must agree with the catalog or the card goes to review.
- Quarantine review UI (view images, pair manually, discard).

## M3: first physical test (needs Patrick and the Windows PC)
- Verify fi-7160 media handling for cards (manufacturer spec), PaperStream settings (blank page skip off, multifeed detection, card size).
- Run 25 expendable cards: 50 images, 25 cards, zero mispairings, restart recovery. Record in TEST_RESULTS.md as physical.
- Read the driver page side (TWEI_PAGESIDE) if pytwain allows it.

## M4: inventory and physical locations
Permanent UUIDs and SKU scheme (`PKM-B001-R02-0047`), box/row/divider/position assignment by scan order, printable labels, duplicate-copy handling, correction history.

## M5: pricing and liquidation
Price sources with timestamps and confidence; strategies (quick, balanced, max); net proceeds with configurable fees, shipping and supplies; individual vs lot vs bulk recommendation; verify current eBay fees.

## M6: eBay sandbox validation and remaining eBay work
Run the publish flow against sandbox with a test account; verify Media API, bulk limits, publish idempotency; switch ending to withdrawOffer; order and sold sync; reconciliation job.

## M7: condition assessment
Front and back defect detection as estimates, required review for high value or uncertainty, mapping to eBay descriptors.

## M8: dashboard and UI
Navigation per the brief, exception-first review with keyboard shortcuts, AI provider dashboard, reports.

## Cross-cutting, scheduled into M2/M4
App authentication and LAN-only binding; NAS image backup; structured logging; backup and restore procedure.
