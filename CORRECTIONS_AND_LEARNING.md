# Corrections and learning (milestone 11)

Every time you correct an identification, the system keeps a private, auditable record of what it predicted and what you decided. The records can be replayed against newer algorithms. Nothing here changes production behaviour by itself.

## What is recorded

A row in `id_corrections` (scanner database, outside Git) whenever, in Review or through `POST /api/cards/{id}/correct`:

| Event | Kind |
|---|---|
| You choose a product other than the prediction (including choosing one for an unresolved card) | identity |
| You choose a different edition product (for example Shadowless vs Unlimited) | edition |
| You change a finish or printing that the system had set | printing |

Accepting the proposed identity, or answering an open finish question, is a confirmation and is not recorded as a correction.

Each row keeps:
- the original prediction (product, status, printing, needs, base identity, readers);
- the ranked candidates (up to 10), the confidence and the last evidence lines;
- the algorithm version (`recognizer-v1`, or whatever identified the card);
- the corrected product and printing, the reason (yours, or "chosen from the candidates" / "chosen by catalog search"), and the time;
- the scan paths and their SHA-256.

Undo in Review marks the row `revoked` (the record stays, for audit).

## Lifecycle

`recorded` -> `verified` (you check it on the Corrections page) -> `development` (a verified example joins the development set). `revoked` at any time.

- Only verified examples can join the development set. The API refuses anything else (409).
- There is no way to put a correction in a validation set: a corrected card is inventory the system has already seen, so it can only be development. Its group is `product:<id>`, so front, back and rescans of that card stay together.
- `GET /api/learning/development-set` lists promoted examples in the benchmark format (`scripts/benchmark_v2.py`).

## Replay

```
sqlite3 ~/pcs-private/scanner-link-test/scanner.db ".backup /tmp/replay-copy.db"
.venv/bin/python scripts/correction_replay.py --db /tmp/replay-copy.db --mode fast [--json OUT]
```

Replay runs the recognizer on each example's original scan, after checking its SHA-256 (a changed or missing scan is reported, never scored). It stores one result row per example and algorithm version in `id_correction_replays`, and the Corrections page shows the latest. Use a copy of the database: replay writes result rows.

## What does not happen automatically

- No retraining and no threshold changes. A change to production behaviour needs an evaluation (dev and calib, then a held-out set once) and your approval, like every other change.
- Pre-existing behaviour, unchanged (a decision for you, see VALIDATION_HANDOFF.md): since milestone 2, a person's confirmation or correction also adds that card's scan to the confirmed-reference library, which visual matching uses for that exact product. It supports only its own product, but it is a form of learning that is already live.

## Pages and API

- Corrections page (`g l`): list with filters, verify, add to development set, revoke, last replay per row.
- `GET /api/learning/corrections[?status=]`, `POST /api/learning/corrections/{id}/status` (`verified`, `development`, `revoked`), `GET /api/learning/development-set`.
- Tests: `tests/test_m11_learning.py`.
