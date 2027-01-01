# Collection scalability (milestone 11)

How the application behaves with large collections, what was changed, and what is still slow. Harness: `scripts/scale_bench.py`. It builds synthetic inventories of 1,000 to 100,000 cards from real catalog products (about three copies per product, 78% identified, a mix of finishes, conditions and confirmations, stored routes). Each size is served by an isolated scratch server with no scanner, no language models and no images, and the page calls are timed. Private results: `~/pcs-private/m11-scale/`. Simulated.

## Before and after (same databases; before = `49fbb32`, after = `cc55b74` plus background refresh)

| Measure (seconds unless stated) | 1,000 | 10,000 | 50,000 | 100,000 |
|---|---|---|---|---|
| Dashboard, repeat request | 0.13 / **0.001** | 1.47 / **0.001** | 7.72 / **0.001** | 15.46 / **0.001** |
| Dashboard, first request after a card change | 0.13 / n.m. | 1.47 / **0.10** | 7.7 / n.m. | 15.5 / **0.04** |
| Dashboard, first request after start (cold) | 0.18 / 0.26 | 1.55 / 1.80 | 7.99 / 9.51 | 16.0 / 18.6 |
| Review queue, repeat | 0.08 / **0.007** | 0.86 / **0.007** | 4.47 / **0.007** | 9.04 / **0.007** |
| Review queue, after a card change | 0.08 / n.m. | 0.86 / **0.30** | 4.47 / n.m. | 9.04 / **2.59** |
| Inventory search, all (200 rows) | 0.019 / **0.007** | 0.24 / **0.016** | 1.22 / **0.051** | 2.31 / **0.098** |
| Inventory search, text | 0.018 / **0.002** | 0.23 / **0.018** | 1.21 / **0.086** | 2.40 / **0.138** |
| Valuation summary, repeat | 0.055 / **0.001** | 0.64 / **0.001** | 3.56 / **0.001** | 7.13 / **0.001** |
| Grading candidates, repeat | 0.018 / **0.001** | 0.20 / **0.001** | 1.19 / **0.001** | 2.37 / **0.001** |
| Collection analytics, first / repeat (new) | 0.50 / 0.002 | 1.60 / 0.003 | 5.75 / 0.003 | 11.0 / 0.003 |
| Analytics drill-down page of 100 (new) | 0.002 | 0.003 | 0.012 | 0.024 |
| Memory after the page calls (MB) | 205 / 375 | 343 / 439 | 906 / 1,256 | 1,594 / 2,283 |
| Startup to first response | 0.88 / 1.08 | 0.89 / 1.09 | 0.88 / 1.07 | 0.88 / 1.32 |

n.m. = not measured at that size.

**Other timings (after):**
- **Loading every card:** 0.26 s at 10,000 cards, 2.8 s at 100,000.
- **Duplicate detection** over perceptual hashes: 0.01 s and 0.5 s.
- **Background queue:** enqueue 100,000 jobs in 27 s (duplicates merged); claim and complete 0.6 ms per job at 1,000 queued, 4.5 ms at 100,000.

## What changed

- **Change tracking.** Card `updated_at` has one-second resolution, so triggers now raise a per-row `rev` and a global `data_version` counter on every insert, update and delete.
- **Whole-result caches** (`app/services/doc_cache.py`) for the dashboard, valuation, collection analytics, grading rows and review queues.
  - A result is reused until a card, reservation, grading decision, centering reference, quarantine entry, external operation or setting changes.
  - Overview pages (dashboard, analytics) may be up to 5 s old while cards are processed, and after a change they return the last result at once while recomputing in the background.
  - Interactive lists (review queue, grading) are always current.
- **Incremental review items:** only cards whose revision or duplicate set changed are recomputed.
- **Inventory search in SQLite:** filtering, ordering (storage slot index) and paging happen in the database, and only the returned page is decoded.
- **Drill-down paging:** the Collection page's drill-downs are paged (100 per page); nothing loads the whole collection into the browser.
- **Images:** thumbnails and images are served one at a time, on request, from the derivative files; no page loads high-resolution images in bulk.

## Still slow, and why

- **First computation after a start** (dashboard, analytics) is a full pass: about 2 s at 10,000 cards, 19 s at 100,000. Card decoding (JSON details) and per-card routing dominate.
- **Review queue after a change** at 100,000 cards: 2.6 s (reading 100,000 revisions and the duplicate map each time).
- **Memory** grows with the per-card review memo: about 2.3 GB at 100,000 cards.
- **Next steps if the collection grows past 20,000 cards:** per-card memos for valuation and routing (like the review items), a lighter card projection for overview pages instead of full card decoding, and warming the caches at start. None is needed at the current size (22 cards) or at 10,000.

Sol's models are never loaded by these pages; the benchmark ran with language models disabled.
