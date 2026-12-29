# Review workflow

The Review page is where a person resolves what automation could not: product choice, edition, finish, condition and image exceptions. Code: `app/services/review.py` (rules), `app/routers/review.py` (API), `web/src/m4/Review.tsx` (UI). Screenshots: `docs/screenshots/03` to `08`, `12`.

Identification confirmation and eBay publishing approval are separate. Nothing on this page approves, publishes, revises or ends a listing.

## What a card asks

Each card asks only the question that is still open (`review.question`):

| Question | When | Choices and keys |
|---|---|---|
| Choose product | Several catalog products remain (status review with candidates) | Candidates 1 to 5 with catalog image, set, number, price range, visual distance and differences (another set, stamped or promo variant). A region-by-region comparison of the scan and the highlighted candidate (stamp area, both number corners, set symbol) sits under the list. |
| Search catalog | No candidate | Search box prefilled with whatever was read (name, number); results by name, set or number (e.g. `pikachu 58/102`). Picking one records the selection as a manual search. |
| Edition | Family match (Base Set vs Shadowless) or printings that differ only by edition (1st Edition vs Unlimited) | F, U, or digits; a family edition selects the other catalog product. |
| Finish | Exact product known, several printings | Only that product's catalog printings (N Normal, H Holofoil, R Reverse Holofoil, F/U edition printings, digits for others) with their prices. Impossible finishes never appear. |
| Finish deferred | As above, but every printing is priced and even the most valuable one would not reach the minimum net proceeds for an individual listing | In its own queue. The finish stays unknown; the card goes to a lot or bulk; an individual draft still needs the finish. |
| Condition | Identity and printing resolved, condition not yet reviewed | 1 NM, 2 LP, 3 MP, 4 HP, 5 DMG. No condition is ever assumed. |
| Image exception | Quarantined, skipped sheet, missing back, pairing warning | Information only; rescan or fix pairing. |

The panel also shows: physical location and SKU, value range (minimum to maximum plausible over what is still possible), estimated net proceeds (from the minimum, after assumed fees and shipping), why the card needs review (the gate's reason and the last evidence lines), flags, and the evidence and review history.

## Viewing the card

- Large front image; Space switches to the back.
- Z toggles zoom; the mouse wheel zooms at the cursor; drag pans; double click resets.
- The viewer shows the listing view (the whole card with about 4 mm of scanner background when the scan has a visible edge); for condition questions it shows the lossless condition view. O loads the untouched original scan.
- Magnifiers and the candidate comparison are positioned relative to the card inside the image, so the corner magnifiers show the real card corner and its edge.
- Eight magnifiers under the image: collector number (left and right), set symbol, stamp area and the four corners. Clicking one zooms the viewer onto that region.
- The next five cards and their front images are preloaded.

## Keyboard

All keys are single keystrokes (plus Ctrl or Cmd+Z), so each can be mapped to a Razer Naga side button or a Stream Deck key without device software. Change them in Settings > Review shortcuts (stored in the browser; duplicates are highlighted).

| Key | Action |
|---|---|
| Enter | Accept the highlighted choice |
| 1 to 5 | Choose option 1 to 5 |
| N / H / R | Finish: Normal / Holofoil / Reverse holofoil |
| F / U | Edition: 1st Edition / Unlimited |
| Space | Front / back |
| Z | Zoom |
| O | Full-resolution original |
| S | Skip |
| B | Toggle bulk review mark |
| V | Flag for verification (supplemental photo or physical check) |
| ← / → | Previous / next card |
| ↑ / ↓ | Move the highlight |
| / | Focus the catalog search |
| Ctrl/Cmd+Z | Undo the last action |

Shortcuts are ignored while typing in a text field (Escape leaves the field). Routine actions need no confirmation dialog because every action can be undone. After a successful choice the next card opens automatically.

## Undo, stale data and safety

- Every action is a row in `review_actions` with the card's state before and after. Undo restores the "before" state of the identity fields (status, product, needs, printing, condition and flags) and removes the confirmed reference the action added. Undo is refused if the identity was changed again since then. A later price update does not block it.
- Any change to identity, printing or condition clears the stale suggested price, the listing draft and publishing approval, and records what was cleared (`details.invalidations`). The card is then re-priced: through the job queue when workers run, otherwise immediately. Undo never restores an approval.
- Cards with an eBay listing (status other than not listed or draft) cannot change identity from review.
- A manual choice keeps the original prediction (`details.prediction_original`) and adds the scan as a confirmed reference for that exact product only (`confirmed_references`). Unverified predictions are never learned from.

## Grouped review

Tick cards in the queue list and use Apply to set the same condition, finish, bulk mark or verification flag on that explicit list. The dialog lists every selected card and stays disabled until "I checked these cards individually" is ticked. The server also requires `confirm=true`. Each card is recorded separately (shared `group_id`) and can be undone on its own. Cards that were not selected are never touched. Product selection cannot be applied in bulk.

## Queues and sorting

Queues (`GET /api/review/queue?queue=...&sort=...`): all unresolved, finish only, finish deferred, edition only, candidate selection, missing collector number, possible promotional stamp, Japanese, high value, condition, potential grading, possible duplicates or rescans (front image hash within 6 bits, or the same product twice in one batch; never merged automatically), low-value bulk, unidentified, image exceptions, flagged for verification.

Sorting: physical scan order, highest potential value, largest price difference, review priority, lowest confidence, fastest to resolve (finish, edition, condition, candidates, search), set, issue.

## Economic priority

`review.priority`: value at stake = price spread + a quarter of the minimum value. A $0.10 versus $0.15 choice scores 0.08; a $5 versus $500 choice scores 496. A card with no price signal gets the configurable "unknown value" priority ($5 by default) and is never treated as worthless. The bulk flag needs a known low maximum value, never low recognition confidence. Thresholds are settings (Settings > Review economics): high value $20, bulk below $0.50, minimum listing net $1, extra condition inspection $10, grading candidate $75, manual pricing $100, unknown-value priority $5. Values are TCGplayer market references for Near Mint, not eBay comparables.

## Sessions and second passes

- Start session measures active review time (HUMAN_EFFORT_METRICS.md). Pause, Resume and End are on the queue panel. The session remembers the current card, so a refresh or restart resumes in place; without a session the browser remembers the queue, sort and card.
- End shows the session summary.
- `POST /api/review/second-pass` queues unresolved cards for a thorough second pass on their existing records (job `reidentify`): no rescan, no new inventory record, and a person's confirmed identity is never overwritten.

## Supplemental photos (finish evidence)

A flatbed scan may not show holofoil reliably. Static scans can show printed differences (1st Edition stamp, Shadowless border shadow, promo stamps, set symbols); foil needs light at changing angles. For finish and edition questions the panel has Attach photo (phone camera on mobile browsers): take a photo with a light at an angle so foil areas flash, or a close-up of a stamp. Photos are stored locally (`data/supplemental/<card>/`) and listed on the card. They never decide a finish automatically. V flags a card for this check and puts it in the verification queue.

## Batches, drafts and the card drawer (milestone 5)

- **Batches**: progress per batch (processing, needs attention, awaiting review, complete), every sheet in feed order with why it is not ready, and quarantined sheets with their own images: choose front and back, front only, or not a card. The sheet keeps its slot and SKU.
- **Drafts**: tabs Ready to approve, Blocked (with the reason), Approved, Bulk, All; a preview of the local draft (title, price, condition, item specifics, description, both photos). Approve one, or several with an acknowledgement; every listing check runs again per card. Approval does not publish.
- **Card drawer**: status with reasons, approve or unapprove, draft preview, second pass, identify again, swap front and back (asks first; clears identity, price, draft and approval).
- **Notices** (top bar): batch finished or needs attention, scanner unavailable, stalled processing, transfer, storage and job errors; browser alerts when allowed.

## Triage and condition (milestone 6)

- The review screen opens on **Actionable exceptions**, sorted by financial impact and uncertainty. Bulk and lot cards are not in it; they are listed under "Bulk and lot inventory".
- **Condition questions** show front and back side by side (one zoom and pan), overlays of the measured corners and edges (D), eight corner magnifiers, and the suggestion panel: suggested grade (pre-highlighted), confidence, observations and reasons. Enter confirms, 1 to 5 corrects. No suggestion means "confirm by eye".
- **High-value cards** ($50 and more by default) first ask to confirm the identity and printing (Enter).
- Magnifiers for the collector number, set code and anniversary logo come from where they were found on this card.
- I toggles side by side for other questions.

