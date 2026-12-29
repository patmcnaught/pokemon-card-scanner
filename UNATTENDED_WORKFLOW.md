# Unattended workflow (milestone 5)

Goal: load cards into the fi-7160, start the scan, walk away; come back to review only the
exceptions and approve drafts. Accuracy, reliability and minimum human effort first; speed second.

## End-to-end audit

| Step | Where | State | Manual today | Notes |
|---|---|---|---|---|
| Scanner service available | Windows PC | Codex's scan_server; must run as a service at login/boot | Codex: confirm it starts by itself (WINDOWS_HANDOFF.md M5-1) | Sol shows "scanner unavailable" as one notice and keeps retrying |
| Start scan | Browser (Dashboard > Scanner) or the scanner's own button | `POST /api/scanner/scan` (600 DPI duplex by default, optional sheet count) | none for the owner (one click) | A hardware-button start is a Windows-side option (M5-2) |
| Duplex acquisition, driver metadata | Windows | TWAIN event loop, per-page manifest (page side, sequence) | none | verified physically by Codex |
| Edge-preserving 600 DPI images | Windows | overscan + fixed crop + 180 degree rotation was done by Codex outside the app for the test batches | **yes: must become automatic on Windows** (M5-3) | Sol accepts either the converted PNGs or raw overscan pages; customer images need the DPI in the manifest |
| Transfer to Sol | Sol pulls | automatic every 60 s (`TRANSFER_INTERVAL`), resumable, nothing ingested until every file matches its checksum | none | "Fetch now" button on the Dashboard |
| Checksums | Sol | sha256 per page against the manifest | none | mismatches keep the batch in the incoming folder and retry |
| Front/back pairing | Sol | driver page side + sequence + front-first loading + confirmed back templates; anomalies quarantined | only quarantined sheets | resolved in the browser (Batches page) |
| Identification | Sol | recognizer (OCR, set codes, catalog, visual, anniversary logo, local models) | only cards sent to review | modes below |
| Local AI escalation | Sol | qwen4, qwen3-vl:32b when it can change the outcome | none | skipped for same-artwork reprint pairs |
| Inventory allocation | Sol | one permanent slot and SKU per physical sheet at ingest | none | slots never shift, also for quarantined or skipped sheets |
| Pricing and profitability | Sol | TCGplayer reference, fees, net, individual/lot/bulk, reverse holo routing | none | prices are references, not sold comparables |
| Image derivatives | Sol | original, recognition, condition (lossless), listing, thumbnail | none | whole card with 4 mm background when the scan shows the edge |
| Local eBay drafts | Sol | built for every identified card | none | blocked until condition is reviewed (never assumed) |
| Exceptions | Browser | Batches, Review, Drafts, card drawer | yes, by design: the owner's part | every blocked card says why |
| Batch completion report | Sol | one notice per batch (completed, or intervention required) with counts | none | Dashboard bell and browser alerts |
| Backup to NAS | Sol | `NAS_BACKUP_DIR`; retried while the NAS is offline | none | not configured in the preview |

No routine PowerShell, SCP or Python remains in the intended owner workflow once M5-1 and M5-3
are done on Windows. Remaining one-time setup: the LaunchDaemon install on Sol (sudo, once), the
scanner token on both machines, and the production instance (below).

## Processing modes

| Mode | What it does | When |
|---|---|---|
| Fast | OCR, catalog, visual, qwen4; no escalation | quick look |
| Balanced (default) | Fast + escalation to qwen3-vl:32b when it can help | everyday |
| Thorough | Balanced + a second pass on unresolved cards, inline | small batches |
| Unattended (new) | Balanced first pass for every card; unresolved cards get the thorough pass as a separate low-priority job that waits until the batch's first passes are done | scan and walk away |

Evidence: on the simulated test5 set the thorough pass added 21 correct of 795 (0 wrong) at
1.8x the time per card; on the physical batches the modes gave identical results after the
reprint work (all cards resolved on the first pass). Unattended delivers the thorough pass's
gains without delaying the straightforward cards. Recommendation: use Unattended for
walk-away batches; the default stays Balanced until the next physical batch measures it.
Thresholds are the same in every mode.

## Failure recovery (simulated; never on the owner's hardware or network)

| Failure | Behaviour | Test |
|---|---|---|
| Scanner PC disconnected | transfer retries with backoff; one "scanner unavailable" notice that clears when it is back; scans stay on the scanner PC | test_operations::test_scanner_outage_is_one_notice_and_clears |
| Network interruption during transfer | partial files kept in `.incoming`, next pull resumes; nothing ingested until checksums match | test_scan_transfer (resume after network drop, checksum failure) |
| Sol or app restart, power interruption | jobs that were running return to the queue at start (`recover`); slots allocated atomically; files written to a temporary name and renamed | test_pipeline_core (restart recovery, 8 concurrent allocators), test_processing (restart mid-processing) |
| Local AI model failure | the job fails and retries with backoff; the model reader's own errors are caught and the card goes to review | test_operations::test_model_failure_is_retried_and_counted_as_recovered |
| Corrupted or incomplete transfer | checksum mismatch: retried, never ingested | test_scan_transfer, test_pairing (checksum mismatch does not cascade) |
| Duplicate batch submission | a batch is ingested once (skipped if its session exists); rescans of a card are flagged as possible duplicates, never merged | test_processing (ingest twice), review duplicates queue |
| Missing fronts or backs | quarantined (with page side and sequence checks); slots kept; resolved in the browser | test_pairing (60+), test_back_templates, test_operations (quarantine resolution) |
| Database lock or interrupted write | SQLite with 30 s busy timeout; each update a single transaction; queue claims are atomic | test_pipeline_core |
| Insufficient disk space | transfers and ingest wait (transient retry) with one "low disk space" notice; the watchdog clears it when space is back | test_operations::test_low_disk_space_pauses_ingest_and_notifies |
| NAS backup unavailable | backup jobs retry; processing continues | test_processing (NAS offline then back) |
| Processing stalled | watchdog notices jobs running longer than `STALL_MINUTES` (30) | test_operations::test_watchdog_reports_stalled_jobs_and_clears |

Never: silent loss of a card (every sheet is a record, also quarantined or skipped ones),
duplicate inventory records (ingest is idempotent; quarantine resolution and pairing correction
reuse the existing record), misassociated photographs (pairing changes only within a sheet's own
images, with history), shifted slots (allocated once, never reused).

## Instances on Sol

- **Preview** (now): `http://192.168.1.18:8420/?token=...` (token in `~/pcs-private/preview/preview.env`),
  isolated database built from the private physical batches (`scripts/preview_build.py`), LAN
  only (192.168.1.0/24 and loopback) plus the token. Started detached; boot persistence needs
  `sudo deploy/preview/install-preview.sh` once.
- **Production** (next): the same run script with a production env file (`PREVIEW_ENV=...`,
  real database path, `SCANNER_TOKEN`, `AUTO_TRANSFER=true`, `PROCESSING_MODE=unattended`) and its
  own LaunchDaemon. Not created yet: it needs the scanner token from Codex's Windows setup.

## Scanner integration on hardware (verified by Codex, 2026-12-29)

Codex validated two dashboard-initiated physical batches end to end: **27 cards, 54 images**, delivered to the scanner-connected instance on Sol (port 8421).

**Verified physically:**
- Windows scan service starts automatically at Windows login, with a dedicated SSH identity and a supervised SSH tunnel to Sol.
- 600 DPI calibrated duplex overscan; automatic crop and rotation on Windows; original images preserved.
- Atomic PNG batch delivery and automatic transfer to Sol.
- Sequential inventory allocation, unattended recognition and second-pass execution on Sol.

**Not yet tested physically:**
- Recovery after a Windows reboot mid-batch or between batches (startup at login is configured; a reboot with work in flight has not been exercised).
- Interruptions: paper jam or double feed mid-batch, cancel during a batch, network or tunnel loss during transfer, Sol restart during transfer or processing.
- Sol side: the port 8421 server was started from an SSH session and is not supervised by launchd, so it does not restart after a Sol reboot (and may stop if that session ends). A LaunchDaemon like the preview's (`deploy/preview/install-preview.sh`) needs the owner's sudo.

