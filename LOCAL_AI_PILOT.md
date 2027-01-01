# Milestone 11.5: local AI development pilot

Five bounded development tasks for this repository were run on Sol's local models through the existing proposal-only gateway, on 2027-01-01. Every proposal was reviewed by reading it against the real source; none was executed, applied, merged or deployed. Baseline commit `ec075b7`. The proposals themselves stay outside Git (`~/pcs-private/m11_5/runs/`), as untrusted generated code.

Reusable workflow, client and templates: ai-platform `templates/sol-proposal/README.md`, `scripts/solpropose.py`.

## What was found (discovery)

| Item | Finding |
|---|---|
| Gateway | `~/Homelab/ai-worker/gateway.py`, forced command of the restricted key `mars-to-sol-ai-worker` (no source-address restriction, `restrict`). Checkout on branch `codex/proposal-v2` (98a168f): the v2 protocol (review, tests, Markdown, 32K context) is what actually runs, although its doc still says "development only". Not modified |
| Queue | LaunchAgents `com.soullink.ai-worker.proposals` and `.dashboard` running since 2026-12-19; 11,925 proposals and 122 failures in history, all from Mars, none queued. `execution_validation: disabled` on the status API |
| Validators | Both VM validators disabled (status API, readiness report). Nothing changed |
| Models | `qwen3-coder-next:latest`, `qwen3.6:35b-mlx`, `qwen4:35b-a3b-nvfp4` installed and accepted by the gateway (also `qwen3-vl:32b`, not allowed by the gateway). Coder alone may use 32K context |
| Mars client | Soulwatch `tools/worker.py` (+ `tools/protocol.py`, `LOCAL_WORKER.md`) in `Documents\foreverlink\Soulwatch` on Mars, config `dev/worker/studio.json` pointing at sol with identity `sol_ai_worker_ed25519`. The key exists in Mars's `.ssh`. Generic v2 `submit TEMPLATE --reviewed SHA` works for any project's template |

### Mars to Sol connectivity: blocked from a remote session

From a non-interactive SSH session on Mars (the only way to reach Mars from sol), Windows `ssh.exe` hangs right after printing its version, before connecting. That happens for every variant: the dedicated key, no key at all, stdin closed or piped, a new console. A TCP test to sol port 22 from the same session succeeds, and no connection ever arrives at sol. The Mars history (11,925 jobs) shows the client works from Mars's own desktop session, so this is a limitation of nested Windows OpenSSH sessions, not of the gateway or the key.

- **Not done:** no change to Mars's SSH configuration, no copy of the key, nothing bypassed.
- **Left over:** two idle `ssh.exe` processes on Mars. One (started 2027-01-01 09:54) is from my first probe; one (2026-12-30) is not mine. Killing them was refused by the safety classifier; they hold no queue slot. One matching idle `gateway.py` on sol waits on stdin; it ends when that connection closes.
- **To verify the Mars path:** in a PowerShell window on Mars itself (Codex or Patrick), from the Soulwatch folder: `& $p -IB tools/worker.py --version 2 jobs`. The five templates are already on Mars in `dev\worker\pcs-m11_5\` (ignored folder) with matching SHA-256 values in `~/pcs-private/m11_5/templates.sha256`.

For the pilot, the tasks were submitted on sol through the gateway program itself (`python3 gateway.py` with `SSH_ORIGINAL_COMMAND=proposal-worker`, one envelope per call). That is exactly what the restricted key runs, and the same method Sol's readiness audit used. It goes into the same queue and daemon and uses the same models, and the replies were checked with the Mars client's `protocol.py`, unchanged.

## Benchmark (all inference local on sol, Ollama; no cloud generation)

| Task | Model | Prompt tokens | Generated | Time (s) | Gen tokens/s | Retries | Gateway result |
|---|---|---:|---:|---:|---:|---:|---|
| 1 centering regression tests | Qwen3-Coder-Next | 4,867 | 2,079 | 30.9 (13.9 to first token, model load) | 121.9 | 0 | proposal |
| 2 synthetic_cards.py extensions (whole file) | Qwen3-Coder-Next | 5,924 | 9,595 | 79.8 | about 120 | 1 | **failed**: invalid JSON, then invalid Python |
| 2r same, as a new module | Qwen3-Coder-Next | 1,679 | 2,037 | 17.0 | 123.5 | 0 | proposal |
| 3 id_eval.py reporting | Qwen3-Coder-Next | 2,031 | 3,631 | 30.2 | 123.1 | 0 | proposal |
| 4 calibration isolation tests | Qwen3-Coder-Next | 11,010 | 10,613 | 90.6 | 121.6 | 1 | proposal |
| 5 fingerprinting critique | Qwen3-Coder-Next | 2,526 | 2,157 | 18.3 | 123.0 | 0 | proposal |
| 5b same critique | Qwen4 | 5,092 | 3,672 | 30.6 | 145.0 | 1 | proposal |
| **Total (7 jobs)** | | **33,129** | **33,784** | **297** | | | 6 proposals, 1 failure |

Token counts and times come from Ollama's final counters as reported by the gateway (they include the retry attempt). Queue wait was 1 to 2 s per job. Tokens per second is generated tokens over the generation time of the last attempt.

## Review of each proposal (read, not run)

| Task | Verdict | What was wrong | What was useful | Review effort |
|---|---|---|---|---|
| 1 | **Needs revision** (about 3 of 12 tests usable) | Invented behaviour: expects abstention for plain silver, dark blue on black, blur 2.5 and a 0.25 mm rule line, while existing tests show those measure accurately. Expects a full-art abstention without passing `print_layout`, with the wrong reason text. Expects a measurement for full-width copyright text (existing test says abstain). Duplicates the diamond test | No-DPI abstention, 7 degree rotation abstains, 3 degree rotation stays accurate; its list of further test ideas (e-Reader layout, extreme widths) | High: each expectation had to be checked against centering code and existing tests |
| 2 | **Reject** (nothing returned) | Rewriting a 6.7 KB file inside a JSON string: attempt 1 invalid JSON, attempt 2 invalid Python | Showed the task shape was wrong | None |
| 2r | **Needs revision** (3 of 4 functions usable) | `silver_metal`: `np.tile` gives shape (h,1,w) and `cv2.blur` drops the noise channel axis, so the sum broadcasts to (h,h,w), about 24 GB for one scan. Its blur kernel smooths vertically, not horizontally. `reflective` caps highlights at 500 whatever the density; stripes under 1 mm; rotation ignored; 1 px offset against make_card's `int()` margin | `copyright_touch` and `scanner_artifacts` are sound: default is an identical copy, input never modified, seeded randomness | Medium |
| 3 | **Usable after small fixes** | Incorrect-card list only in JSON, not in the report; IDs present in one file only are dropped silently; p-value rounded to 3 decimals (0.0004 prints 0.0); changelog text added to the docstring | Correct Wilson interval and exact McNemar test (both stated examples reproduce), `--json`, existing numbers untouched | Low: about 15 minutes |
| 4 | **Needs revision** (about 5 of 13 tests usable) | Dropped the `env` fixture import shown in the excerpt, so all 6 database tests would error. `regroup` test passes `manual:regrouped` (the function adds the prefix itself). `compare` test ignores `REFERENCE_UNC_PTS` (0.5), which was in the source. One test duplicates an existing one. Does not test that validation references are never used for tuning, or an import arriving with the other split | `group_key` tests (3), `summarize` test, hash split test (tautological) | High |
| 5 (Coder) | **Usable as input**, with 3 factual errors removed | Says the 0.14 margin is "just over half" of the measured gap (it misread the 0.016 distribution gap); attributes upscaled catalog borders to real full-art cards (synthetic only); says the surface is "deployed as a core component" (it never decides alone) | Double feeds (20% of trials) have no reported quarantine result; no false-positive rate for the 25-inlier artwork rule; same-print-run copies need a dedicated measurement; sleeve and second-scanner experiments | Medium |
| 5b (Qwen4) | **Usable** | One overstatement ("thresholds already in production"; M11 is not deployed) | The document never states the numeric "clearly different" surface threshold (0.45); no split of the 978 unresolved between synthetic and real; no accuracy reported for 180 degree cards or for one unseen card scanned twice in a run; no cost per comparison | Low |

Summary: 0 of 6 proposals could be taken unchanged. One script change (task 3) and the two critiques were worth having. Test suites written without seeing the behaviour they assert were mostly wrong, and wrong in the dangerous direction: several tests would have pinned incorrect behaviour as required. Whole-file rewrites inside the JSON reply failed outright. Qwen4 wrote the more accurate critique; Qwen3-Coder-Next was faster on code but invented APIs and thresholds whenever the source it needed was not in the prompt.

## Cloud tokens

Measured for this whole milestone (from the brief to this report, `cloudcost.py`): 59 calls, 43.8k output tokens, 8.81M cache-read tokens, **1.34M weighted input-equivalent**, with an average context of 152k per call. The high context came from continuing the long Milestone 11 session; discovery (reading the gateway, finding and diagnosing the Mars client) was about half the calls.

Estimated savings per task, in Claude output tokens, comparing Claude writing the same deliverable against preparing, reviewing and fixing the proposal. These are estimates, not a measured A/B run:

| Task | Claude writing it directly (about) | Template + review + fixes (about) | Estimated net |
|---|---:|---:|---:|
| 1 | 2,000 | 1,000 + 500 + 1,500 | -1,000 |
| 2 + 2r | 2,000 | 1,600 + 500 + 400 | -500 |
| 3 | 3,500 | 700 + 400 + 500 | +1,900 |
| 4 | 5,000 | 900 + 500 + 3,500 | 0 |
| 5 / 5b | 2,000 | 600 + 500 + 300 | +600, plus findings I had missed |

Net: roughly break-even on output tokens, and clearly negative overall once each extra Claude turn's context is counted (each review turn here re-read about 150k tokens). Savings need: a fresh session with a small context, all templates prepared in one call and submitted in one background command, task shapes from the "good fits" list, and fewer review turns.

## What worked, what is blocked, what next

**Worked:**
- Real local inference through the authorized gateway for all tasks, with no validators enabled and nothing executed.
- A lead-side client on sol (`solpropose.py`) that reuses the Mars protocol checks and removes the Claude, Mars and Codex copy step when Claude runs on sol.
- The same template format works from Mars.
- Critiques from both models found real gaps in PHYSICAL_FINGERPRINTING.md.

**Blocked:**
- Exercising the Mars client from sol (nested Windows SSH hang, above).
- `test_delegate.py::test_lower_score_round_reverted_to_best` in ai-platform fails, independent of this work.

**Recommended next steps for Claude:**
1. Simplest architecture: Claude on sol uses `solpropose.py` directly; Codex on Mars keeps `worker.py --version 2`; both share templates and the one queue. No new service, key, port or scheduler.
2. Use local proposals for: small new modules and script changes with exact interfaces, and document or code critiques (Qwen4). Do not delegate test suites unless the full source of the code under test and the existing tests fit in the prompt, and never take a generated expectation without checking it against the code.
3. Take task 3 and the valid critique findings into a normal change after approval: McNemar and Wilson in `id_eval.py` with the three fixes; a PHYSICAL_FINGERPRINTING.md revision stating the 0.45 threshold, the unresolved split and the double-feed quarantine result.
4. Start CardEdge work in a fresh session, and keep each local task below the "poor fits" line.
