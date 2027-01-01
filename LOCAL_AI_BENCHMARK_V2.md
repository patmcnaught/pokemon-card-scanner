# Milestone 11.6: local AI development efficiency benchmark

Run on sol, 2027-01-01, at baseline commit `0f70bfd`, in a fresh Claude Code session. The question: does handing bounded CardEdge-style tasks to Sol's local models cut cloud (Claude) tokens without losing quality? **Short answer: no, not for tasks of this size.** The local models wrote good code (90% usable with small or no fixes, best model 94 of 95 hidden tests). But a precise spec for a function under 100 lines costs Claude more output tokens than writing the function itself, and reviewing the proposals added more on top. Local peer review did not help.

Everything needed to rerun the benchmark is in `benchmarks/local_ai_v2/`. The generated proposals stay outside Git in `~/pcs-private/m11_6/runs/` because they are untrusted. No application code changed.

## 1. Method

| Step | What happened |
|---|---|
| Baseline | Cloud usage was recorded at session start: 2 calls, 60.2k context per call before any work. That number is the fixed floor: system prompt, tools, and the auto-loaded `CONTEXT.md` + `STATUS.md` |
| Specs | 8 tasks in `specs.py`, one spec per task, the same for every model. Each spec has exact signatures, types, units, required behaviour, invalid-input exceptions, boundaries, tolerances, at least 3 worked examples, complexity limits and acceptance criteria. Each is a new standalone module with no existing code to rewrite. Templates run 2.1 to 3.4 KB, well inside the 11.8 KB gateway budget |
| Control | Claude implemented all 7 code tasks (`reference/`) **before** seeing any local output, from the same specs |
| Hidden tests | `acceptance/check_t1..t7.py`, 95 tests. Written from the specs and checked against the reference (95/95). Never shown to the models |
| Local runs | 24 jobs (8 tasks x 3 models) went through the existing proposal-only gateway using `solpropose.py`, all with the same settings: 16K context, 4K output, 1 retry |
| Review | First an AST screen (`screen.py`: imports allowlist, no I/O, exec or dunder access). Then Claude read every module and wrote down a verdict **before** any execution (`results/static_verdicts.txt`) |
| Execution | Only **after** static review, under `sandbox-exec` (no network, no writes outside a temp folder, 60 s limit) using `run_acceptance.sh` |
| Peer review | Pre-registered on t2, t4, t5, t7. Stage A: the Coder proposal from the main run. Stage B: Qwen4 critiques it against the spec. Stage C: Coder revises once, only where Stage B reported defects. Stage D: Claude review plus hidden tests |
| Critique task | t8: a design doc with seeded mistakes (`t8_flawed_design.md`), scored against `t8_answer_key.md` (11 points) |
| Cloud accounting | Phase timestamps (`results/phases.txt`), then `cloudcost.py --since/--until` on this session's transcript |

What "executed" means here: every pass/fail number below comes from actually running the hidden tests. Each run came after Claude had read the code. Nothing was run on Mars, so no Mars validation package was needed. The gateway's VM validators stayed disabled.

## 2. Results per task

Hidden tests passed (static verdict in brackets: U usable unchanged, M minor fix, X major defect). In all 22 runs, the static verdict predicted the test result exactly: every failure was foreseen, and there were no false alarms.

| Task | Qwen3-Coder-Next | Qwen4 | Qwen3.6 | Defects found |
|---|---|---|---|---|
| t1 centering % | 15/15 (U) | 15/15 (U) | 15/15 (U) | none |
| t2 uncertainty | 15/15 (U) | 15/15 (U) | 15/15 (U) | none |
| t3 group split | 10/11 (M) | 11/11 (U) | 10/11 (M) | Coder, Qwen3.6: NaN fraction accepted (all records go to train) |
| t4 synthetic borders | 17/17 (U) | 17/17 (U) | 16/17 (M) | Qwen3.6: an all-border row is never detected |
| t5 transform | 10/11 (M) | 10/11 (X) | 4/11 (X) | Coder: an empty list is rejected. Qwen4 and Qwen3.6: the inverse is computed as transform(-angle, -t), which is wrong whenever translation is non-zero. Qwen3.6 also calls `.dtype` on a list, so every list input crashes |
| t6 accuracy report | 11/11 (U) | 11/11 (U) | 11/11 (U) | none |
| t7 duplicates | 14/15 (M) | 15/15 (U) | 15/15 (U) | Coder: recursive find without union by rank gives RecursionError on a chain of 20,000 images |
| **Tests passed** | **92/95** | **94/95** | **86/95** | |
| Fully correct modules | 4/7 | 6/7 | 4/7 | |

**t8 design critique** (11 seeded points): Qwen4 **10/11** (missed only the left/right ratio formula), Coder **7/11** (missed JPEG, nearest-neighbour resampling, metric choice and the auto-merge), Qwen3.6 **6/11** (missed JPEG, DPI, rotation origin, interpolation and the **leakage** split). One false claim: Qwen3.6 called the "133% shown as 57/43" example inconsistent, but it is consistent (1.33/2.33 = 57%). My own answer key originally made the same mistake; I corrected it.

**Usable proposals:** 19 of 21 code modules were usable unchanged or after a minor fix (90%), and 14 of 21 (67%) were usable unchanged. All 3 critiques were usable as input. Overall: 22 of 24 (92%) usable with minor or no corrections.

## 3. Model comparison

| | Qwen3-Coder-Next | Qwen4 35B A3B | Qwen3.6 35B MLX |
|---|---|---|---|
| Correctness (hidden tests) | 92/95 | **94/95** | 86/95 |
| Math accuracy | one edge case (empty input) | inverse transform wrong | inverse transform wrong + crash |
| Instruction following | invented one rule (rejects non-string ids in t7) | stricter types than the spec in places (harmless) | longest code: 158 to 177 lines on t4 and t7, over the 100-line target |
| Fabricated APIs | none | none | none |
| Memory / robustness | recursion limit at scale (t7) | none found | none found |
| Critique (t8) | 7/11 | **10/11** | 6/11, 1 false claim |
| Generation speed | 124 tok/s | 150 to 169 tok/s | **262 to 334 tok/s** |
| Mean time per code task | 14.1 s | 11.8 s | 7.6 s |
| Retries (JSON) | 2 of 8 | 0 of 8 | 1 of 8 |

Self-contained specs with exact signatures removed the pilot's main failure: no model invented an API this time. The coding-specific model did **not** win. Qwen4 was the most accurate on both code and critique. Qwen3.6 was about twice as fast as Qwen4 but the least careful.

## 4. Local peer review (Stages A to D)

| Task | Stage A (Coder) | Stage B (Qwen4 critique) | Stage C (Coder revision) | Outcome |
|---|---|---|---|---|
| t2 | 15/15 | "no defects" (correct) | not needed | no change |
| t4 | 17/17 | 3 defects, all false or out of scope (asked for vectorised measurement and border_value checks the spec did not require) | followed the critique and **introduced a regression** (`argmax` on an all-border row): 16/17 | worse |
| t5 | 10/11 | found the real bug (empty input), but listed it after a false "inverse is wrong" defect it then disproved in its own text, plus 4 minor validation points; 1,301 words against an 800-word limit | revision prompt overflowed the 16K context (my template), then at 32K: invalid JSON twice, abandoned | no change |
| t7 | 14/15 | "no defects": named the recursion risk but filed it under "Not checked" | not triggered | real bug missed |

Result: one real defect caught out of three (t4 had none), three false positives, and one regression introduced. Claude still had to review everything, and now there was more text to read. **Local peer review did not reduce Claude's review burden, and on t4 it made the code worse.** Reviewing directly against hidden tests was both cheaper and exact.

## 5. Cloud consumption (measured, `cloudcost.py`)

Weighted = input + 0.1 x cache read + 1.25 x cache write + 5 x output (input-equivalent at Anthropic's relative prices).

| Phase | Kind | Calls | Avg context | Cache read | Cache write | Output | Weighted |
|---|---|---:|---:|---:|---:|---:|---:|
| Planning, reading pilot + tooling | one-time | 7 | 69.5k | 426.0k | 60.3k | 10.8k | 172.0k |
| Spec writing (8 tasks + flawed doc + key) | recurring | 4 | 89.8k | 346.2k | 13.0k | 10.4k | 103.0k |
| **Direct implementation, 7 tasks (control)** | recurring | 2 | 97.4k | 188.7k | 6.2k | 5.3k | **53.3k** |
| Hidden tests + review/run tooling | one-time (tests are recurring in either path) | 3 | 106.9k | 310.6k | 10.1k | 9.0k | 88.7k |
| Submission + wait | recurring (1 call at best) | 7 | 116.0k | 801.3k | 10.7k | 7.4k | 130.4k |
| Static review of 21 modules | recurring | 4 | 130.9k | 500.3k | 23.3k | 4.1k | 99.5k |
| Execution, peer review, t8 scoring, troubleshooting | one-time / experiment | 11 | 156.9k | 1.71M | 19.7k | 7.0k | 230.2k |
| Reporting (docs, commit) | one-time | 3 | 172.4k | 498.4k | 18.7k | 18.2k | 164.4k |
| **Whole session** | | 41 | 120.5k | 4.78M | 162.1k | 72.2k | 1.04M |

Input tokens were negligible (under 100 in total). Local side: 30 jobs, 47.3k generated tokens, 396 s of inference. That is 24 main jobs (37.2k generated tokens, 310 s) plus 6 peer-review jobs. It cost no cloud tokens.

**Context target missed.** Average context was well over the 30k target. The floor at session start was already 60k per call, about 11k of it from `CONTEXT.md` + `STATUS.md` (M11.7 measurement; this report first estimated 30k), which are loaded into every call of every session. Reading 21 proposals and writing about 25 files pushed the average up to 157k by the end. Most of the floor is Claude Code's own system prompt and tools, so the 30k target is below the fixed floor of an interactive session.

**Infrastructure troubleshooting** (inside the experiment row): two shell path mistakes, one revision template that overflowed the 16K context, and one auto-mode denial. I had combined screening and executing the unreviewed t4-C revision in a single command, and the denial was correct. I split it into review first, then run.

## 6. Recurring cost comparison and break-even

Per batch of 7 small code tasks, measured in this session at about 100k lead context:

| Path | What it takes | Weighted |
|---|---|---:|
| Claude writes directly | 1 call (5.3k output) | **53k** |
| Delegate to local | specs (about 90k of the 103k) + 1 submit call (about 15k) + review of **one** model's output (estimated 40k; 21 modules cost 99.5k) + 3 minor fixes (estimated 25k) | **about 170k** |

Delegation cost about **3 times** as much as writing the code directly. The cause is structural, not model quality. A precise spec averaged **1.3k output tokens per task**, while the finished implementation averaged **0.76k** (Claude) or 1.2k (local). For small functions, the spec is longer than the code. Reading the proposal back into context and fixing it then adds to that.

Break-even for one task, with I = output tokens Claude would spend writing it, S = spec tokens, R = review and fix cost in weighted tokens:

    delegation saves tokens only if 5 x I > 5 x S + R

With measured S of about 1.3k and R of about 5k per task (single model, lean context): **I > 2.3k output tokens**, roughly 200 to 250 lines of new code per 1.3k-token spec, at 90% usability or better. That is about three times this benchmark's task size. The window is also narrow: the gateway caps output at 4 to 8k tokens, and the pilot's 9.6k-token whole-file rewrite failed. So delegation only pays for large, repetitive, new-file work, such as many similar validators, data classes, fixtures or boilerplate, described by a short spec.

In steady state in a lean 40k-context session, the ratio barely moves: direct is about 31k per batch, delegated about 95k. The spec output dominates either way.

**Critiques are the exception.** The document already exists, so the "spec" is about 300 tokens, the output is about 1.5k words, and the findings are independent. Qwen4 found 10 of 11 seeded flaws for a few thousand weighted tokens of Claude reading. That is roughly break-even on tokens, and positive on quality.

## 7. Success criteria

| Criterion | Result |
|---|---|
| 30% recurring cloud savings on suitable tasks | **Not met.** About −200% (3x cost) for small functions. Critiques are roughly break-even |
| 70% of proposals usable with minor or no corrections | **Met:** 92% (22/24); 67% unchanged |
| Peer review reduces cloud review | **Not met:** 1 true catch, 3 false positives, 1 regression |
| No critical issue survives review | **Met:** all 9 defects (8 in the main run, 1 regression) were found statically, then confirmed by execution |
| Reliable structured output | **Mostly:** 29 of 30 jobs valid on the final attempt, with 5 retries. The failure was the larger revision prompt (t5-C) |
| No regression in safety controls | **Met:** proposal-only gateway, validators off, nothing applied, execution only after review and only in a no-network sandbox |

## 8. Lessons

- A benchmark's own key needs checking: my hand-computed t2 expectation (3.75 instead of 1.25) and one answer-key claim were wrong. Running the reference caught the first; a model caught the second.
- Static review of under-100-line modules by Claude was exact here (22 of 22). Hidden tests are still cheaper than reading, because they cost one line of output per module.
- The expensive part of local delegation is not the local model. It is Claude's spec and the reading that follows.
