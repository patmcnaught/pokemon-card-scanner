# Human effort metrics

The main engineering metric from milestone 4: how much human work 1,000 physical cards need. Code: `app/services/review.py` (`summarize_actions`, `effort_categories`), API `GET /api/review/metrics`, `GET /api/review/sessions/{id}`; Dashboard "Review effort (measured)"; session summary dialog.

## What is measured, and how

- **Active interaction time** per card, measured in the browser: time counts only while the page is visible and the last keyboard or mouse input was less than 30 s ago. Idle gaps are excluded. The time is sent with each review action (`active_ms`) and stored in `review_actions`.
- Everything else comes from recorded actions and card state. Nothing is simulated. No measured human time exists yet: the numbers below the line are benchmark question counts, and real times will come from Patrick's first review sessions.

| Metric | Definition |
|---|---|
| Cards reviewed | Cards with at least one action that was not undone |
| Median / P95 seconds per card | Over the active time summed per card |
| Actions per reviewed card | Actions that were not undone ÷ cards reviewed |
| Cards per minute | Cards reviewed ÷ active minutes |
| Corrections per 100 cards | Selections that changed an automatic prediction or were not the top candidate |
| Review completion rate | Cards resolved in the session ÷ queue size at session start |
| Identification minutes per 1,000 cards | Measured active time on identification actions ÷ inventory size × 1,000 |

Effort categories for the whole inventory (per card): no identification intervention; finish deferred (low value); one confirmation; multiple selections; manual catalog search; supplemental photo or verification; still unresolved; condition review required; listing approval required.

## Benchmark question counts (not measured human time)

What a reviewer would be asked per 1,000 cards, from the held-out benchmark results (`scripts/review_buckets.py`; catalog images and simulated scans; condition review is always needed and not counted here):

| Question | test2 (1,401 cards) | test3 (699, with escalation) | test5 (795, balanced) |
|---|---|---|---|
| None (identity and printing automatic) | 319 | 379 | 369 |
| Finish: needs a decision | 237 | 101 | 248 |
| Finish: deferred (no printing would be listed individually) | 216 | 298 | 195 |
| Edition | 8 | 1 | 13 |
| Choose among candidates | 184 | 170 | 131 |
| Catalog search | 36 | 50 | 45 |

Against the targets (identification only):
- "95% resolved automatically or with one confirmation": test2 96.4%, test3 95.0%, test5 95.5% balanced and 96.1% thorough (everything except catalog search).
- "Less than 5% needing substantial manual investigation" (catalog search): test2 3.6%, test3 5.0%, test5 4.5% balanced and 3.9% thorough.
- "Less than 15 human minutes per 1,000 cards": not measured yet. Without the deferred finish questions, test3 leaves about 270 one-click decisions (finish, edition, candidates) and 50 searches per 1,000 cards. At an assumed 2 s per click and 30 s per search that is about 9 + 25 = 34 minutes: catalog searches dominate, so reducing retrieval failures (number not read) matters more than faster clicks. This is an assumption, not a measurement.

test4 counts and the test5 fast and thorough columns are in BENCHMARK_RESULTS.md "Milestone 4".

## Operational metrics (milestone 5, primary)

Dashboard "Human effort" and `GET /api/metrics/operations`: human minutes per 100 cards (measured from active review time; a separate estimate for still-open questions at 2 s per click, 4 s per condition, 30 s per catalog search, labelled as an assumption), identification / finish / condition intervention %, manual actions per batch, incorrect automatic acceptances (automatic matches the owner changed), jobs recovered after interruptions, draft-ready %, bulk-recommended %. Processing time is secondary (Local AI panel).

## Triage effect (milestone 6)

On the 13-record preview the open review actions went from 13 (a condition review for every card) to 0 (10 routed to bulk, 3 to lot). Both counts are question counts, not measured time. The Dashboard estimates remaining human minutes from the open questions (labelled as an assumption) and shows measured minutes per 100 cards once review sessions exist.

