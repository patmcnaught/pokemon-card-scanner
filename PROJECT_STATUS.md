# Project Status

Last updated: 2026-12-28 (sol), milestone 3 (identification accuracy). Branch `dev/sol-phase0-1` (not merged).

Scope: eBay is the only selling marketplace. TCGplayer (via TCGCSV) is used only for catalog identification and as a reference price. The TCGplayer CSV exports are deprecated.

Labels: hardware-tested / software-tested / simulated / unverified (definitions in TEST_RESULTS.md). **Nothing is hardware-tested yet.**

## Pipeline status

| Stage | Status | Label |
|---|---|---|
| Windows scan service: duplex, 300/600 DPI, per-page writes + manifest, token auth, cancel, logging | Implemented; acquisition now uses pytwain's event loop (the old loop could deliver at most one image) | simulated (fake pytwain); unverified on hardware |
| Driver page metadata (TWEI_PAGESIDE, TWEI_DOCUMENTNUMBER, image layout document number) | Read per page and stored raw in the manifest | simulated; whether PaperStream provides them is unknown until `diagnose.ps1 -FeedTest` |
| Install / start / stop / diagnostics scripts | Implemented | simulate mode software-tested on Sol; PowerShell never run |
| Transfer to Sol (sha256-verified, resumable, staged) | Implemented, auto-polling job | software-tested (real services, localhost) |
| Front/back pairing | Manifest v2: driver sheet numbers when available, else duplex order with visual verification; first anomaly quarantines the rest of the batch | simulated (60 tests incl. drops before the manifest) |
| Visual front/back classification | Local OpenCV features + learned back library; no LLM | simulated; thresholds need calibration on real scans |
| Inventory: permanent UUID, SKU, batch, scan order, box/row/divider/position, labels | Implemented; every physical sheet (incl. quarantined and skipped) keeps its slot | simulated + software-tested end to end |
| Persistent job queue (transfer, ingest, identify, price, draft, backup) | Implemented; restart recovery, retries, pause/cancel, NAS retry | simulated + software-tested end to end |
| Local identification (milestone 3 recognizer: region OCR, catalog, visual matching, qwen4 + qwen3-vl:32b escalation, calibrated gates) | Implemented; three decision levels (base identity, exact product, printing) | software-tested on independent held-out sets: test2 77.8% correct / 0.21% wrong (1,401 cards); test3 77.8% / 0.14% with escalation (699 cards), English 85.8% |
| Manual corrections and confirmed-reference library | Implemented (API) | simulated |
| TCGCSV catalog (English + Japanese) | Downloaded and indexed on Sol (59,564 cards) | software-tested |
| Pricing (eBay price from TCGplayer reference, fees, shipping, supplies, individual/lot/bulk) | Implemented; all costs are settings | simulated; fee defaults unverified |
| Local eBay listing drafts | Implemented; never claims unknown finish or unreviewed condition | simulated + software-tested |
| Publishing safeguards (selection, approval, confirmation, environment, audit, idempotency) | Implemented (first milestone) | simulated |
| Condition assessment | Not built; condition must be set by the reviewer (no Near Mint by default for publishing) | missing |
| Review UI for queue, inventory, drafts, quarantine | API only | missing (UI) |
| Orders / sold sync, repricing schedules | Not built | missing |
| Auth on the main app | Not built | missing |

## eBay documentation check (official Inventory and Media API contracts, 2026-12-28)

| Item | Finding | Code |
|---|---|---|
| Image upload | No Inventory API image method exists; Media API `createImageFromFile` (POST /commerce/media/v1_beta/image/create_image_from_file, multipart field `image`, scope sell.inventory, 201 with Location header, URL via getImage) | Fixed in milestone 1; sandbox host unverified |
| Trading card condition | USED_VERY_GOOD + descriptor 40001 with 400010/400015/400016/400017 | Fixed |
| Title / description / images | Title max 80, description max 4000, up to 24 images | Enforced in drafts |
| Bulk limits | 25 per bulkCreateOrReplaceInventoryItem, bulkCreateOffer, bulkPublishOffer, bulkUpdatePriceQuantity (one SKU per price call) | Client chunks by 25 |
| Ending a listing | withdrawOffer (POST /offer/{id}/withdraw) ends a listing; deleteOffer is for unpublished offers | Fixed (was deleteOffer) |
| Repricing | updateOffer replaces the whole offer | Fixed in milestone 1 (bulkUpdatePriceQuantity; field names partly unverified) |
| getOffers empty vs 404, publishOffer on a published offer, Media API sandbox host, category 183454 item specifics | Not verifiable without credentials or from the docs read | Unverified; handled defensively |

## Blockers needing Patrick

1. **Physical test window on the gaming PC:** Codex needs the PC (not while gaming) to follow WINDOWS_HANDOFF.md, and your OK for one inbound firewall rule limited to Sol's address.
2. **25 expendable cards with numbered back stickers** for the acceptance test.
3. **eBay sandbox account and API keys** in Sol's `.env` (never in git) to validate the eBay calls; production stays disabled.
4. **Public repository:** still public; consider making it private (BRIEF.md contains a Tailscale IP and host names).
5. **Local worker question (open since milestone 1):** may sandboxed local workers run their generated tests for this repo? Until answered, the lead writes the code.

## Next

ROADMAP.md: physical acceptance test and calibration (pairing thresholds, geometry convention, sheet source), review UI for queue/quarantine/drafts with condition entry, eBay sandbox validation, then condition assessment.
