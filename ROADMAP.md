# Roadmap

Ordered by what blocks a safe end-to-end run on real cards and by human effort per 1,000 cards (the primary metric since milestone 4). Each milestone ends with tests, a VALIDATION_HANDOFF.md update and a push.

## M1 (done): baseline, pairing, safe publishing
App starts on Sol; DB read crash fixed; manifest-based duplex batches; verified transfer; pairing with quarantine; explicit, approved, selected-card publishing; local vision provider; cloud off by default.

## M2 (done): walk-away pipeline
Persistent queue, batch ingest, drop-safe duplex pairing with visual verification, driver metadata, catalog index and local identification, inventory slots and SKUs, pricing, local drafts, Windows package, 133-card benchmark.

## M3 (done): identification accuracy
Multi-stage recognizer (region OCR, catalog, feature print + SIFT, qwen4 with qwen3-vl:32b escalation, calibrated replayable gates), decision levels, corrections and confirmed references, independent held-out benchmarks (test2 1,401, test3 699 cards).

## M4 (done on this branch): identification refinement, review and inventory workflow
Collection profile (World Championship exclusion), back-design inference removed, shared metrics and the test3 reporting correction, processing modes with a thorough second pass, rapid review workspace (keyboard-first, zoom, magnifiers, candidate comparison, finish/edition/condition questions, catalog search, undo, grouped review, sessions), economic priority and deferred finish questions, effort metrics, dashboard, inventory browser and storage map, supplemental photos, LAN access guard, new held-out sets test4 and test5, model cleanup.

## Now: physical validation (started 2026-12-29: first 2-card batch, pairing, cropping and set codes fixed)
WINDOWS_HANDOFF.md: diagnostics, feed test, 25-card sticker test, restart and interruption tests at 300 and 600 DPI duplex. Then calibrate pairing (sheet source, DUPLEX_FIRST_SIDE, classifier thresholds, geometry) and rerun identification on real scans: English, Japanese, normal, holo, reverse holo, duplicates, vintage, promos, controlled missing images. Measure real review times.

## Then, in order of measured effort saved
1. Retrieval when the number is not read (largest source of catalog searches): vintage number crops on real scans, set-symbol matching, name + HP filtering.
2. Stamp and edition evidence from real scans: 1st Edition stamp, Shadowless border, promo stamps (template comparison against the candidates' references).
3. Finish evidence: measure what 300/600 DPI scans show for holo and reverse holo; supplemental angled-light photo analysis only if scans cannot.
4. eBay sandbox validation (OAuth, Media API, offers, publish, withdraw, reprice), then order and sold sync.
5. Condition assessment as estimates with required review.
6. Pricing refinement with timestamped sources and verified fees.

## Cross-cutting
App user accounts (only the LAN guard and optional token exist); NAS image backup verification; backup and restore procedure; structured logging.
