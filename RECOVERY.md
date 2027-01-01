# Reliability and recovery (milestone 11)

What happens when something fails, how the system recovers, and the test that proves each case. Every case is simulated in isolated temporary folders; none touches the scanner, a live database or eBay.

| Situation | Behaviour | Proof |
|---|---|---|
| Transfer interrupted | A batch is ingested only when every file matches the scan server's checksum; the next pull resumes | test_pairing (interrupted scan, checksum mismatch), transfer tests |
| Incomplete image pair | The sheet is quarantined with a reason; the rest of the batch continues | test_pairing |
| Corrupted image file | The card is not matched; the other cards process; no duplicate slot; the ingest job completes once | test_m11_recovery |
| Checksum mismatch | Not ingested until it matches; never cascades into other sheets | test_pairing |
| Same batch delivered twice (same or another folder) | Second ingest is a no-op ("already ingested"); SKUs unchanged | test_processing, test_m11_recovery |
| Restart during processing | Queued and running jobs recover; ingest is not repeated; no duplicate slots | test_processing (restart mid-processing), test_pipeline_core (queue restart) |
| Database contention | 12 threads writing details to the same cards: no lost writes, no lock errors (30 s busy timeout, merged detail writes) | test_m11_recovery, test_pipeline_core (concurrent allocation) |
| Local AI model unavailable | The model call fails and is retried; cards stay unresolved, never guessed | test_operations (model failure retried), test_local_vision |
| Identification pipeline or catalog missing | Identify jobs retry later; cards stay held, never routed to bulk or a lot | test_m11_recovery |
| NAS unavailable | Backup retries until the NAS returns, then copies everything | test_processing (NAS offline then back) |
| Calibration registration fails | The scan is cancelled at once, so it can never finish as inventory | test_m10_calscan |
| Calibration folder missing after registration | The inventory database keeps its own record of calibration batch ids: ingest skips the batch and the database refuses a session for it (fail closed) | test_m11_recovery |
| Scanner disconnect | Transfer reports the scanner unreachable and retries; scans on the scanner PC are not lost; an incomplete batch is flagged | test_operations, test_pairing |
| Repeated requests (retries, double clicks) | Jobs are unique per kind and target: a repeat never creates a second job, including eBay publish jobs | test_m11_recovery |

## Retries never duplicate

- SKUs and storage slots are allocated once per physical sheet, in one transaction (concurrent allocation test).
- A session (batch) is created once; a second delivery is skipped.
- Jobs are keyed by kind and target (`INSERT OR IGNORE`): one listing job per card.

## Calibration data fails closed

A calibration batch id is written in three places at scan start (inventory database, calibration database, `registry.txt`). Any one of them is enough to refuse inventory ingest and inventory sessions. If reading the calibration store fails, the error stops the transfer: it never falls back to inventory ingestion.

## Recovering a deployment

Backups and rollback scripts from each 8421 deployment live in `~/pcs-private/deploy-8421-*`. See VALIDATION_HANDOFF.md for the current one.
