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

## 2026-12-28 (M3): Three identification levels; no low-value shortcuts
Base identity (name + number), exact product (TCGplayer productId) and printing (finish/edition) are separate decisions. A card can be an exact product match whose printing still needs confirmation; publishing and drafts stay blocked until it is confirmed. Edition siblings (Base Set / Shadowless) and finish variants listed as separate products (Mirror Holofoil, Poké Ball / Master Ball patterns) are product families: the family is certain, the member is a printing decision. Low value no longer allows a guessed exact product (Patrick's instruction); low-value unresolved cards are tagged for bulk review.
Rejected: economic tie-breaking (it produced the Battle Academy false positive).

## 2026-12-28 (M3): Independent benchmark sources
Queries from pokemontcg.io card images, references from TCGplayer images (via TCGCSV), ground truth by validated set mapping; splits by base card (dev / calibration / held-out test). Japanese queries are TCGplayer images (same source, disclosed). Both sources state no licence for images (TCGCSV's FAQ calls card images a grey area): everything stays local and gitignored; no full-catalog image download without Patrick's approval.
Rejected: same-image query/reference benchmarks for visual claims (leakage).

## 2026-12-28 (M3): Visual matching with built-in engines first
Apple Vision feature print (built into macOS) and OpenCV SIFT inliers against on-demand candidate references (TCGplayer 400 px, cached). On 118 dev candidate pools SIFT alone picked the truth 88%, feature print 83%, pHash 76%; agreement of feature print and SIFT was correct 94% of the time, so margins are calibrated rather than trusting agreement.
Rejected for now: CLIP/OpenCLIP/DINOv2 (model downloads plus a PyTorch install; only if built-in engines prove insufficient, with approval); a full-catalog nearest-neighbour index (needs a bulk image download).

## 2026-12-28 (M3): The local model selects, it does not identify
qwen4 receives the card, an enlarged number strip and the listed candidates, and returns an option or 0 (cannot tell). Its answer is accepted only when it agrees with the visual winner; it is never sufficient alone and its self-reported confidence is not used.

## 2026-12-28 (M3): Acceptance gates are a pure function of recorded signals
Every decision stores its signals (pools, visual scores, model choice). Thresholds are chosen by replaying the gates on the calibration split for a precision target, then fixed and evaluated once on the held-out test split.

## 2026-12-28 (M3): qwen4 first, qwen3-vl:32b escalation
qwen3-vl:32b made a quarter of qwen4's wrong candidate choices but is about 28 times slower; it is asked only when qwen4's choice is not accepted. A new gate accepts when both models choose the same candidate and both visual engines rank it first (calibration +21 / 0 wrong; test3 14 accepted / 0 wrong). Rejected: "two models agree" without visual (calibration +30 / 2 wrong); qwen3-vl as the only chooser (too slow for every card).

## 2026-12-28 (M3): Physical evidence before more models
World Championship Deck products are excluded for cards whose back was recognized as standard during pairing (assumption to verify). Stamped and theme-deck variants require model agreement even as the only candidate. Single-candidate visual confirmation uses calibrated thresholds (an earlier hand-set value silently cut Japanese coverage on test3: every threshold is now calibrated or justified by a recorded error).

## 2026-12-28 (M3): Held-out sets are used once
Each fix informed by a held-out set is followed by a new, disjoint held-out set (test, test2, test3). Reported held-out numbers are always from runs made before the fixes they informed; post-hoc replays are labelled as estimates. Dataset and result files are never overwritten.

## 2026-12-28 (M4): Owner-confirmed collection profile instead of back-design inference
World Championship Deck products are excluded through a reversible collection-profile setting (`EXCLUDE_WORLD_CHAMPIONSHIP`, default true, persisted in settings), because the owner confirmed the collection has none. The M3 rule that treated a paired back as a recognized standard back is removed: pairing only associates images (Codex M3 review). An exclusion never counts as evidence: a candidate made unique by it still needs positive visual support. Rejected: keeping the back inference (wrong premise); building World Championship back detection (owner said not to); deleting catalog records (irreversible).

## 2026-12-28 (M4): One metrics implementation; family matches are not resolved
`app/services/id_metrics.py` defines every identification and workflow level (base identity, exact product, family, exact printing, finish, edition, review, printing-only confirmation, condition review, draft and approval eligibility) and is used by the benchmark summaries, the dashboard and the review queues. Prompted by the test3 report (264 vs 277 "printing known"): 13 matches whose product lists no or only unpriced printings had no "finish" need and looked resolved; such matches now need a finish confirmation.

## 2026-12-28 (M4): Processing modes change evidence gathering, never acceptance
Fast (no escalation), Balanced (default, qwen3-vl:32b escalation) and Thorough (Balanced plus a second pass on unresolved cards: every number region at 3x with five preprocessing variants, the title band, twice the visual candidates). All modes use the same gate. A second pass runs on the existing record (job `reidentify`) and never overwrites a human-confirmed identity.

## 2026-12-28 (M4): Defer finish questions that cannot change the outcome
If the exact product is known, every printing is priced and even the most valuable printing would not reach the minimum net proceeds for an individual listing, the finish question moves to a "finish deferred" queue: the card goes to a lot or bulk either way. The finish is never assumed and an individual draft still needs it. Replay on held-out results: 208 of 279 finish questions in test3, 302 of 635 in test2. Rejected: guessing the cheapest finish (fabrication); auto-bulking on low recognition confidence (could hide valuable cards).

## 2026-12-28 (M4): Review actions are undoable rows; identity changes invalidate listing state
Every review action stores the card's state before and after (`review_actions`). Undo restores identity fields and removes the confirmed reference added; it is refused if the identity changed again, and never restores a price, draft or approval. Identity, printing or condition changes clear the suggested price, draft and publishing approval and trigger re-pricing. Bulk changes need an explicit card list and `confirm=true`; product selection cannot be applied in bulk.

## 2026-12-28 (M4): SKU is permanent; location is tracked separately
eBay listings refer to the SKU, so moving a card updates its current box/row/position (with history) and keeps the SKU. Sold or removed cards keep their record and slot; slots are never reused, and the next-slot setting can only move forward.

## 2026-12-28 (M4): LAN-only access guard; no scanner probe by default
The app has no user accounts, so a middleware rejects clients outside loopback and private networks (LAN, Tailscale; `ALLOWED_NETWORKS`), and requires `APP_TOKEN` from non-loopback clients when it is set. No firewall or network change. The dashboard does not contact the Windows scan service unless `SCANNER_PROBE=1`.

## 2026-12-28 (M4): Synthetic demo inventory for UI tests and screenshots
`scripts/demo_fixtures.py` draws placeholder card images and uses real catalog metadata, so screenshots in `docs/screenshots/` contain no card art or private scans (card image licences are unclear).

## 2026-12-28 (M4): Evaluation-only models removed
qwen3-vl:30b and gemma3:27b were removed after checking that no other application, agent or configuration on Sol referenced them (36.1 GB reclaimed). qwen4, qwen3-vl:32b, qwen3.6 and qwen3-coder-next are kept.

## 2026-12-29 (M4): Gate rules from the test5 errors; test6 before the next change
Two automatic errors on test5 led to two narrow rules: no acceptance from a name-only pool for products worth $50 or more (`REC_NAME_ONLY_MAX_USD`), and no acceptance by model and visual agreement when a Classic Collection reprint (same artwork and number) is among the candidates. Each was chosen by replay on every recorded run (calib, test2 to test5) for the smallest coverage cost that removes the error. Rejected: guarding every stamped variant (removes the error but costs 20 to 44 correct matches per test5 run); adding Classic Collection to the stamped list alone (does not stop the error). Because test5 informed these rules, it is no longer a clean held-out set for them; the next gate change is measured on a new set (test6).

## 2026-12-29 (M4): Balanced stays the default mode
On test5, Thorough's second pass was accepted on 21 of 157 unresolved cards, all correct (mostly vintage English numbers), for about 1.8x the mean time per card. It is offered as the targeted second pass from the review screen and as a mode for vintage batches rather than as the default.

## 2026-12-29 (physical test 1): Back classification by feature matching against confirmed backs
The first real fi-7160 batch showed that whole-image thumbnails of two identical backs differ by 0.42 (0.16 counts as a back) because the scanner crops every page differently, and that a 2-card batch never has the three repeated backs the batch-cluster rule needs. Owner-confirmed back scans are now templates compared by SIFT on the central artwork, a RANSAC similarity transform and the aligned correlation. Rejected: loosening the thumbnail thresholds (would let fronts with similar colours pass), requiring larger batches (one-card batches are a real workflow), trusting duplex order alone (a lost page would silently mispair). Calibration: 0 of 1,200 catalog fronts called a back, 120 of 120 augmented real backs recognised from the other back.

## 2026-12-29 (physical test 1): Scanner side metadata and loading orientation are pairing evidence
Codex verified on hardware that the fi-7160 delivers sequential pages, alternating top/bottom side metadata, and the front first with the current loading; the document number stays 1. Pairing now requires one top and one bottom page in sequence per sheet, defaults `DUPLEX_FIRST_SIDE` to front, and accepts a sheet with one unclassified page only when the confident page is on its expected side. Rejected: pairing by side metadata without any visual check (a reversed card would be paired wrong).

## 2026-12-29 (physical test 1): Crop only when the outline is plausibly the card edge
A dark-bordered, hardware-cropped back looked like it had a background and was cropped to a rotated piece of its artwork. A detected outline is now used only with a card aspect ratio, small skew, scanner background outside it and (with the DPI) a card's physical size; otherwise the original image is kept and listing photos are the original scan. Rejected: an outline-to-image area rule (it refused 280 of 400 simulated scans that legitimately have a margin).

## 2026-12-29 (physical test 1): Printed set codes and symbol-tolerant names
Modern cards print "<CODE> <LANG> <number>" and sometimes no total ("MEE EN 009"). Codes map to catalog sets through `app/resources/set_codes.json`, built from the catalog abbreviations and validated by OCR of benchmark images plus the physical fixtures. An unread glyph may only stand for the gender letter or energy type in the candidate's own name, so the collector number decides between Nidoran F and M. Rejected: translating "+" to the female sign globally (it is also how OCR renders energy icons and other marks), and hardcoding the two test cards.

## 2026-12-29 (physical test 2): Separate image derivatives; customer images are a pure pixel crop
Recognition may crop aggressively, but condition and listing images must show the whole card. Derivatives per side: original (immutable), recognition crop, condition (lossless PNG), listing (JPEG), thumbnail. Condition and listing are an axis-aligned crop of the original pixels with up to 4 mm of real background, made only with a valid scan DPI and a validated outline; otherwise the original scan. Rejected: deskewing or perspective-correcting customer images (resampling, and filling the corners would invent pixels), padding to a uniform margin (synthetic background), digital streak removal (would also hide real defects; the scanner is fixed physically instead).

## 2026-12-29 (physical test 2): The scan DPI is evidence for cropping
A dark navy back on a black bed defeated the grey-level background check, and the card's inner frame can pass the aspect check. With the manifest DPI the outline must be a card's physical size (within 5%), and an image already card-sized is the card; the colour-distance detector runs only with a valid DPI. Without a DPI the old conservative path stays (customer images uncropped). Rejected: loosening or tightening only the background threshold (navy vs black and silver vs white need opposite settings).

## 2026-12-29 (physical test 3): Anniversary reprints are separated by a detected logo, never by its absence
Classic Collection reprints keep the original artwork, number and set symbol, so number, name, visual and model agreement cannot separate them. The anniversary Pikachu logo is detected deterministically (edge-shape templates from confirmed physical scans, any position, four orientations); a detected logo resolves a same-artwork pair to the single anniversary candidate when visual matching does not prefer an original. A missing logo keeps the card in review: no physical original has been scanned to show that absence is reliable, and accepting an expensive original for a cheap reprint is the costliest error. Rejected: colour or texture of the border as a decision signal (vintage originals have yellow borders too; recorded only), asking a larger vision model (agreement rules cannot accept these pairs, and the escalations cost up to 145 s per card without changing results), hardcoded card or product lists (the anniversary tag comes from catalog names).

## 2026-12-29 (M5): Unattended processing as a mode, deep passes deferred
Scan-and-walk-away favours completeness over speed, but straightforward cards should be ready first. Unattended runs the balanced pass for every card and queues the thorough pass for unresolved cards as a separate low-priority job that waits until the batch's first passes are done. Rejected: making Thorough the default (delays every batch for the few cards that benefit), lowering thresholds to raise coverage.

## 2026-12-29 (M5): Exceptions resolved on existing records only
Quarantine resolution, pairing correction and reprocessing never create, merge or move inventory records: a quarantined sheet can only be paired from its own images and keeps its slot and SKU; a swap changes the two images of one sheet and clears identity, price, draft and approval. Rejected: re-ingesting a corrected batch (would allocate new slots).

## 2026-12-29 (M5): Notifications in the app first, deduplicated by condition
One notice per ongoing condition (scanner outage, low disk, stalled jobs, failing job kind) and one per finished batch; repeats increase a count. Browser alerts only for new notices. External services are a sink interface for later. Rejected: a notice per card or per retry (noise during an overnight run).

## 2026-12-29 (M5): LAN preview with an app token
The preview listens on the LAN for the owner's Windows PC, restricted to 192.168.1.0/24 and loopback, with a random token (cookie after the first visit). No firewall or network change. Rejected: binding to all networks without a token; exposing through Tailscale (not requested).

## 2026-12-29 (M6): Route by value and expected net; never bulk the uncertain
Owner defaults: under $1 bulk, $1 to $3 lot, $3 to $10 individual when the expected net clears $1, $10 to $50 priority, $50 and more detailed review; all thresholds are settings. A card whose identity, finish (when a printing could be worth $1 or more) or price is uncertain is held for a person, never bulked: a misrouted valuable card costs more than a review. Bulk and lot cards skip individual condition review. Rejected: routing on the maximum plausible value (overstates), routing unidentified cards on their cheapest candidate.

## 2026-12-29 (M6): Condition is a suggestion from measurements plus a local model, confirmed by a person
Deterministic measurements carry the decision where scans show the evidence (corner shape; whitening on dark or coloured borders); the local model adds observations and can only make the suggestion worse, never better. Near Mint requires clean measurements on both sides and the model's agreement. Thresholds stay provisional until the physical calibration. Rejected: model-only grading (qwen3-vl first read every rounded corner as wear; qwen4 says "unsure" for everything), claiming grading accuracy, skipping human confirmation.


## 2026-12-29 (M7): Owner reverse-holo rule only for ordinary reverse holos; same-number variants hold low routes
Premium parallels are separate catalog products with the same number, so a printing name cannot decide. The rule needs an exact Reverse Holofoil printing of a product without a variant marker in a regular set, and any bulk or lot route is held while a same-number variant is worth more or unpriced, until a person confirms the card. Rejected: substring matching on the printing (routed premium parallels to bulk), excluding variants by price alone (needs both product metadata and prices).

## 2026-12-29 (M7): One valuation service; owned value only from resolved cards
Owned reference value counts only cards whose identity and printing are resolved; held cards show a floor separately; candidate ranges are review information. Rejected: summing candidate minimums and maximums (inflated the legacy dashboard to $619.79 on a $173.44 inventory), counting held floors in the total.

## 2026-12-29 (M7): Condition models are observations; budget failures are not retried larger
qwen3-vl:32b exhausts any output budget on half the cards (internal reasoning ignores think off and /no_think); qwen4 never discriminates. Failures are recorded as technical, abstentions as answers, and a model grade must name a defect. Rejected: larger budgets (3x slower, same failure), forcing grades for coverage, pulling another model (no external downloads in scope; candidate for a later evaluation with the owner's approval).

## 2026-12-29 (M7): Background jobs write only their own detail keys
Whole-card writes from concurrent jobs lost drafts and assessments. `merge_details` changes named keys in one IMMEDIATE transaction; completion checks run after the job outcome is recorded. Rejected: locking the whole card per job (serialises the pipeline).

## 2026-12-29: Basic Energy type comes from the card image, never from the collector number (milestone 8)
Why: the same physical Lightning Energy was read "Basic • Energy" on one scan (accepted, the bullet filled in as any Energy type and the number decided) and "Basic 4 Energy" on the rescan (review). The Water Energy was "Basic Energy" and "Basic C Energy". An unreadable symbol is now recognised only inside the Basic Energy title structure, and the type must be established by the central Energy glyph (shape against reference glyphs from catalog images, all eras, plus a card-colour conflict check). A conflicting or unestablished type keeps review, also for the bullet.
Rejected: translating "4", "C" or "+" into types (global OCR substitutions, unsafe for other cards); accepting a unique set code + number match without the type (the brief forbids accepting on the number alone); colour alone (the scanned Lightning icon is orange, close to Fire); a local vision model (slow, and the glyph is a solved deterministic problem).

## 2026-12-29: No floor on the closest-name fallback; generic names retrieve nothing (milestone 8)
Why: the fuzzy fallback gave the closest catalog name at least 0.86, so OCR "Energy" promoted R Energy (EX Team Rocket Returns) above the products supported by the printed set code and number. Scores are now honest similarities; generic words never retrieve; a catalog name that adds a word in front is a different card; a read that stops inside a mechanic suffix ("Mewtwoe") keeps its similarity (one physical card, Mewtwo ex 157/128, had relied on the floor). Candidates are ordered by support (printed set code and number, number, corrected number, name only) before name score, and each records how it was found.
Rejected: keeping the floor with a generic-word blacklist only (the inflation would remain for every other close name).

## 2026-12-29: Oversized anniversary logo found by its layout, not by larger outline templates (milestone 8)
Why: the oversized gold Pikachu silhouette on 30th Celebration Pikachu Rare cards is 2.4x the templates, has no white outline and is crossed by attack text. Scaling the templates to that size scored the two cards 0.34 and 0.39 while plain cards reached 0.39; saturation and averaged-edge templates did not separate either. The logo's own layout (red open "3" and closed "0", two dark ear tips at fixed places, all normalised by the digit spacing) found both cards on both scans with 0 detections on 5,134 non-anniversary catalog images. It only adds presence evidence; a missing logo is still judged by the outline templates.
Rejected: lowering the stamp thresholds or dropping the missing-logo rule (the brief forbids both); templates cut from these two physical cards (they would be tested on themselves).

## 2026-12-29: Printed set codes from region crops only when the crops agree (milestone 8)
Why: Mega Gardevoir ex (position 16) failed on the original scan because the full-card OCR missed "MEP EN 032"; nine region crops read it, but the parser only accepts lines in the bottom fifth of the image, which excludes them. Region crops now parse codes anywhere in the crop, and the code is used only when every crop that read one agrees.

## 2026-12-30: Centering from a shared edge on the median strip profile, with abstention guards (milestone 9)
Why: per-scanline edge detection on real scans locked onto the copyright line in the bottom border of modern fronts and onto texture in glitter borders, giving confident wrong ratios that repeated on both scans (so cross-scan agreement alone could not catch them). The edge is now found once on the median colour profile of 16 strips, refined per strip near it, and the side abstains when text or a symbol sits inside the border, when a weak step could be border texture and a stronger one follows, when opposite borders differ in colour or contrast, or when the uncertainty is large. Validated on synthetic cards with known ratios (all measurements within the reported uncertainty) and by a visual audit and cross-scan agreement on real scans.
Rejected: Hough lines or contour fitting on the whole card (they find art frames as readily as borders); a learned model (no labelled centering data); reporting front top/bottom anyway with a warning (every automatic answer there during development was wrong, so it abstains and the inspector covers it).

## 2026-12-30: Grading standards carry a verified flag; only PSA 10 is verified (milestone 9)
Why: PSA's standards page refuses automated fetches; its PSA 10 wording (front about 55/45, reverse 75/25) was read through search result text from psacard.com. PSA 9 and 8 figures come from secondary sources and are marked unverified in the profile and the UI. BGS and CGC profiles exist but stay disabled until their published tolerances are entered. Verdicts use the measurement uncertainty (pass, borderline, fail, insufficient) and are never presented as a grade.
Rejected: hardcoding remembered tolerances for other companies; a single pass/fail without uncertainty.

## 2026-12-30: Missing grading evidence is "insufficient", never good condition; value uses the existing threshold (milestone 9)
Why: a card must have centering on both sides, measurable corners and edges, confirmed identity and printing and a value before it can be "strong"; anything missing gives "insufficient evidence" with what to do next. Definite evidence against (wear, crease, centering outside the next grade down, a person's condition below NM, value below the owner's `grading_usd` threshold) gives "unlikely". The profitability calculator uses only entered graded prices and fees.
Rejected: a weighted score (hides which evidence is missing); estimating graded prices from raw prices (invented values).

## 2026-12-30: Inspector image modes computed on Sol, not by browser filters (milestone 9)
Why: CSS and SVG filters run at the element's layout resolution, so edge enhancement and sharpening would lose the detail that matters at 15x to 24x. OpenCV computes grayscale, gradient-magnitude edges and an unsharp mask at the full 600 DPI on Sol, cached per card; nothing leaves the machine.
Rejected: client-side canvas convolution of a 1,700 x 2,300 image on every mode change (slow on the review PC).

## 2026-12-31: Grading reservations in their own table; only a confirmed release removes one (milestone 9 fix)
Why: storing the reservation as the card's single decision let "Review later" and "Sell raw" overwrite it, making a reserved card publishable again (found on the 8422 preview). A separate table cannot be overwritten by decisions or by any job that rewrites the card row; an events table keeps the audit trail; the database refuses to store an approval for a reserved card, and the publish guard reads the table on every check and fails closed. Existing set_aside decisions migrate at startup after a backup.
Rejected: keeping the reservation in the details JSON with a separate key (still exposed to stale whole-row writes, the M7 lost-update class); a client-only confirmation (direct API requests would bypass it).

## 2026-12-31: Centering text screening per strip, not per edge (milestone 10)
Why: milestone 9 abstained on the whole bottom edge of almost every modern front because the copyright line sits in the middle of it. The line leaves both ends of the border clear, so each strip is screened on its own (a mark that returns to the border colour and stays there is text) and only the clean strips are used, with at least 3 agreeing strips in each half of the edge. A mark that merely passes near the border colour on the way into the artwork is not a return.
Rejected: masking the copyright line from the catalog image (catalog renders are not aligned to the physical print to a fraction of a millimetre, and the per-strip test needs no catalog); lowering the step thresholds.

## 2026-12-31: A second, independent edge method that must agree (milestone 10)
Why: cross-scan agreement cannot catch a detector that consistently picks the wrong feature. A gradient line-support estimate (pixel gradients of the used strips projected along the deskewed edge) is compared with the strip estimate; a disagreement beyond 0.10 mm or 2.5 sigma abstains and reports both. It found the "Basic Energy" banner and a Delcatty art line as wrong candidates on held-out cards.
Rejected: averaging the two methods (hides a wrong feature); Hough on the whole card (art frames).

## 2026-12-31: Edge-definition uncertainty instead of picking one feature on the blue back (milestone 10)
Why: the back's swirl prints a dark outline up to about 0.13 mm inside the blue border where the art is dark, and none where it is light, so its inner edge is ambiguous; a median jumped between the two by up to 1.6 points as the strip set changed. Widths are now a trimmed mean and the uncertainty includes the spread of the middle 60% of strips, which does not shrink with more strips. Owner references will decide which feature graders use.
Rejected: forcing the dark-outline or the light-art definition without evidence of what graders measure.

## 2026-12-31: Catalog image decides only whether a printed border exists (milestone 10)
Why: the brief allows the catalog to inform feature detection but never the measurement. Catalog renders' border sums differ from the physical cards by up to 0.3 mm, too loose to choose between features, but the uniformity of the band just inside the edge (smoothed over 4 mm so glitter and cracked-ice textures average out) separates printed borders from full art clearly; full-art fronts abstain automatically. Local cache only.
Rejected: catalog border sums as a check (too imprecise); aligning the catalog render to the scan (heavy, and renders are not exact).

## 2026-12-31: Human-verified references in their own table with a fixed split (milestone 10)
Why: references must survive reprocessing, re-measurement and upgrades, and tuning must not leak into validation. References store guides with the image geometry they refer to and the scan hash, live apart from card details, and get a development or validation split once from the scan hash (30% validation). Re-running the detector against them never writes card data. Export and import use JSON without images, matched by hash.
Rejected: marking the card's manual guides as verified (re-measurement and edits would change them); random splits per run (leakage).

## 2026-12-31: Grading standards from the companies' own pages; CGC 10 enabled, BGS not (milestone 10)
Why: PSA 9 and 8 were found on PSA's own article (via search-engine page text, since psacard.com refuses automated fetches) and are now verified with URLs and dates. CGC's grading scale page was read directly: Gem Mint 10 is 55/45 front, 75/25 back (enabled); its Mint 9 figures are stated for sports and non-sports cards only (recorded, unverified for trading cards). Beckett refused fetches and secondary copies conflict, so BGS stays disabled. Pristine 10 (50/50) is not offered: no measurement with an uncertainty can confirm 50/50.
Rejected: entering remembered BGS figures.

## 2026-12-31: Condition corners near the limit are "inspect", not wear (milestone 10)
Why: two scans of the same 22 cards differ by up to 0.03 in corner "missing" (p95), so a corner just over the 0.10 minor limit flipped a card between no suggestion and Lightly Played; a dark corner at contrast 39 crossed the silhouette's fixed threshold and read as Heavily Played. Dark corners are now outlined at half their own contrast, and corners within the measured repeat noise of the limit block Near Mint and ask for a look without making a grade.
Rejected: raising the minor limit (would hide real wear just above it).

## 2026-12-31: Calibration splits by physical card group, not by scan (milestone 10 integrity fix)
Why: the first calibration version chose each reference's split from its own scan hash, so the front and back of one card, or a card and its rescan, could fall in different splits: tuning on one would leak into the validation of the other. References now carry a group (catalog product by default, else the inventory record, or a name a person gives when identity is uncertain), a group always has exactly one split (moved as a whole), mixed groups found at startup or on import go to development, and the database reports any group in two splits (tests assert none).
Rejected: grouping by image similarity (uncertain matches would silently merge or split cards); a split per inventory record only (a rescan is a new record).

## 2026-12-31: Calibration scans in their own store, refused by inventory at every layer (milestone 10)
Why: the owner's stack mixes the 22 inventory cards with about 40 unseen cards; scanning it through the normal flow would allocate SKUs and slots, create drafts and duplicate inventory. A calibration scan is registered by batch id when 8421 starts it (before it can finish), routed by the transfer job into its own folder with a marker, and processed by separate jobs that write only the calibration store; inventory ingest skips it and the database refuses any session from it. The Windows scan server is unchanged.
Rejected: a separate calibration instance (both would pull the same batches from the scan server); a flag on normal inventory cards (they would still consume SKUs and could reach drafts).

## 2026-12-31: Physical identity from border geometry, one to one, never from product alone (milestone 10)
Why: two copies of one product share the artwork and the catalog identity; the cut differs. Repeat scans of the same 22 cards agree within 0.127 mm per border (0.03 mm mean) while three copies of Mega Gardevoir ex differ by 0.199 mm or more; product or artwork must agree as well, since geometry alone matches different cards in 7% of pairs. A Hungarian assignment over the whole run prevents two scans claiming one record; cards with too few measurable borders go to a person.
Rejected: perceptual hash or SIFT alone (cannot tell copies apart); greedy matching (order dependent).


## 2026-12-31: Feed position is never proof of physical identity (milestone 11)
Why: the first calibration reconciliation accepted a repeat scan at the same feed position with borders agreeing on only 4 edges, and gave position a 2.5 score bonus that could pull a copy onto the wrong record if the stack was reordered. Position is now a 0.5 tie-break, given only to candidates that fit the order of matches already supported by independent evidence (forward or reversed stacks, cards missing or added); an automatic match needs identity plus borders on 5 or more edges, or 4 with a matching back surface, and no rival or twin.
Rejected: dropping position entirely (it still resolves honest ties between indistinguishable candidates for the proposal a person confirms); trusting position when the count matches (the expected count is never used).

## 2026-12-31: Back-surface fingerprint as supporting evidence only, with a cohort margin (milestone 11)
Why: aligned high-pass detail of the card back separates the 22 real rescans (0.62 to 0.80) from all 462 different-card pairs (at most 0.55), for any product including full arts. Blur raises every score (4 of 330 augmented different-card pairs reached 0.60), so a match also needs a 0.14 margin over the same scan compared with other cards' backs (augmented rescans 0.152 or more, different cards at most 0.136). The gap is thin and measured on one scanner and day, so the surface supports a match and stops one when it clearly disagrees, but never rejects a candidate or decides alone.
Rejected: the same measure on fronts (three Mega Gardevoir ex copies overlap same-card fronts); an absolute threshold alone; surface disagreement as rejection (a blurred rescan could become "unseen" and leak an inventory card into validation).

## 2026-12-31: Visual-only acceptance when neither number nor name was read (milestone 11)
Why: 33 of 166 unresolved development cards had neither collector number nor name read (mostly Energy and Trainer cards); the right card ranked first for 25 of them, with strong visual evidence. The gate now accepts such a card only with a visual match at the calibrated confirmation strength (distance 0.70 or less, 150 or more SIFT inliers, the same thresholds used to confirm single candidates since 2026-12-28), clearly ahead of every other candidate (0.08 distance margin, 3x inliers), and never when a stamped, same-artwork reprint, anniversary or same-name printing is a candidate or the card could be worth $50 or more. Dev and calib replay: 46 accepted, 0 wrong; held-out test6 measured once: 71.7% to 74.4% correct, wrong unchanged (2).
Rejected: lowering the general acceptance thresholds (raises wrong answers everywhere); a learned ranker (not built: the remaining errors are ground-truth ambiguities and stamped variants, which a ranker on the same signals cannot see); looser visual-only thresholds that also showed 0 wrong on dev and calib (chosen values stay at the existing calibration instead of the edge of the development data).

## 2026-12-31: Same-card special releases in other sets hold a bulk route (milestone 11)
Why: 3,230 catalog card groups share name and number across sets (Cosmos Holo blister exclusives, prerelease and Pokemon Center stamps, Prize Pack, Classic Collection). The premium safeguard only looked at the same set, so an ordinary Lucario 64/99 could be bulked although a $6.50 Cosmos Holo product of the same card exists. Routing now treats those like same-set parallels: bulk or lot is held until a person confirms which card it is. Tags (Master Ball, Illustration Rare, 1st Edition, ...) come from catalog metadata only; texture is never claimed from a scan.
Rejected: detecting foil or texture from static scans (no calibrated evidence); matching by name alone across all sets (plain reprints in regular sets are not variants and would hold too much).

## 2026-12-31: Whole-result caches keyed on a database change counter (milestone 11)
Why: at 50,000 cards the dashboard took 3.7 s and the review queue 2.4 s per request, recomputed on every poll. updated_at has one-second resolution, so it cannot detect changes reliably; triggers now raise a per-row revision and a global counter. Dashboard, valuation, analytics, grading rows and review queues are reused until a card, reservation, grading decision, reference or setting changes; overview pages may be up to 5 s old while a batch is being processed; review items are recomputed only for changed cards; inventory search filters and pages in SQLite.
Rejected: keeping every card object in memory (real cards carry large centering details; gigabytes at 100,000 cards); time-based caching alone (shows stale results after a person's action).

## 2026-12-31: Corrections become a private dataset, never automatic retraining (milestone 11)
Why: the owner wants corrections to improve the system without silent behaviour changes. Each correction keeps the prediction, candidates, evidence, algorithm version, scans and checksums; a person verifies it before it may join the development set (never validation); replay scores any recognizer on them. Changing production needs an evaluation and approval.
Rejected: feeding corrections straight into thresholds or references (the pre-existing confirmed-reference library is flagged for the owner's decision instead).

## 2027-01-01: CardEdge training data is procedural only, truth before rasterisation (milestone 12)
Why: Patrick's decision 2 (no catalog art, scans, outside measurements or pretrained weights). Edges are drawn analytically from signed distances to the true lines, so truth is exact (rasterisation error under 0.01 mm) and every invalid geometry is redrawn and counted, never silently labelled.
Rejected: catalog artwork for the interior (image rights, decision 2); storing rendered datasets (regenerated from seeds and manifests instead).

## 2027-01-01: CardEdge uncertainty inflates for correlated columns (milestone 12)
Why: adjacent columns share receptive fields. Monte Carlo showed i.i.d. least-squares intervals cover only 30 to 56% at realistic correlation; an AR(1) inflation with a Student-t quantile restores 91 to 96%, and a temperature fitted on half the validation set calibrates the rest (94.4% held-out).
Rejected: trusting column agreement as confidence (brief 7D).

## 2027-01-01: CardEdge decoding rules chosen on validation, frozen before the test (milestone 12)
Why: all 20 false measurements at the first validation were miscuts where the inner frame band looked like a border. Adopting centering-v2's opposite-border colour rule, the truth's own 0.30 mm miscut rule and a 20% support share cut confidently wrong from 25 to 6 on validation. The test was evaluated once afterwards.
Rejected: further rule iterations after seeing test results.

## 2027-01-01: CardEdge-M0 is not promoted to any preview (milestone 12)
Why: strong on synthetic data (94.9% coverage, p95 0.096 points against v2's 54.0% and 0.747) but it measures only 22 to 23 of 88 real development axes (v2 66 to 68), mostly saying "no printed border": the synthetic-to-real gap. The refinement step also made synthetic results worse.
Rejected: deploying the combined rule (adds 3 to 5 real axes that still need human verification, slightly worse repeatability). Next: Experiment 2 on the generator gap, with Patrick's approval.
