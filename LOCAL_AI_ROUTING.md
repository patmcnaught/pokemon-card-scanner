# Local AI routing (from Milestone 11.6)

Based on measured results in `LOCAL_AI_BENCHMARK_V2.md` (8 tasks, 3 models, 30 local jobs, hidden tests). These are recommendations; nothing here is activated.

## Who does what

| Work | Route | Why |
|---|---|---|
| Small functions and modules under about 200 lines: math, geometry, validation, splits, metrics | **Claude directly** | Specifying them costs more Claude output than writing them (spec 1.3k tokens vs code 0.76k) |
| Math with a subtle inverse or convention (transforms, propagation, coordinate frames) | **Claude directly** | 2 of 3 models got the inverse transform wrong from an exact formula |
| Integration, changes to existing files, tests of existing behaviour | **Claude directly** | Whole-file rewrites fail in the JSON reply, and tests of unseen behaviour get invented (pilot) |
| Design or document critique before building | **Qwen4** first pass, then Claude reads it | 10/11 seeded flaws found; the document already exists, so the spec costs almost nothing |
| Large new-file boilerplate (over about 2.5k output tokens from a spec under about 1.3k): many similar validators, dataclasses, fixtures, converters | **Qwen4** with hidden tests | The only code shape where break-even is reachable |
| Bulk low-stakes text (docstrings, summaries, changelog drafts) | **Qwen3.6** | 2x faster than Qwen4 (about 300 tok/s); errors are cheap there |
| Prompts needing more than 16K context | **Qwen3-Coder-Next** | The only model the gateway allows at 32K; otherwise no advantage (slowest, 51 GB) |
| Local peer review (one model critiques another's code) | **Do not use** | 1 real catch, 3 false positives, 1 regression introduced |

## Task size

- Delegate only when the expected generated output is at least **twice the spec length**, and about **2.5k tokens or more**.
- Keep each output **under 4k tokens** (the Qwen4 and Qwen3.6 gateway cap). Use the 8k Coder cap only for one file with no JSON-heavy content.
- Ask for **one new file**, never a rewrite of an existing one.

## Prompt template (what worked: 0 fabricated APIs in 24 jobs)

Use `benchmarks/local_ai_v2/specs.py` as the pattern. Every task gives:

1. `objective`: one sentence.
2. `interfaces`: exact signatures, return shapes and formulas.
3. `examples`: at least 3 worked input/output pairs, including one invalid input and one boundary.
4. `criteria`: units, tolerance, the exact exception type for each invalid input, boundary behaviour, complexity and memory limits.
5. `constraints`: the shared COMMON string (Python 3.12, stdlib + numpy, no I/O, no global state, no argument mutation, under 100 lines, state ambiguity in assumptions).

Write the hidden tests from the same spec **before** submitting. Check them against a reference or hand-checked examples; two of my own expectations were wrong.

## Review procedure

1. AST screen (`screen.py`).
2. Claude reads the code and writes a verdict before running anything.
3. Run the hidden tests in the sandbox (`run_acceptance.sh`).
4. Fix small defects directly.

The sandbox run after reading is what made the usable rate measurable. Static reading predicted every result in this benchmark, but reading is the costly step.

**Proposed change for Patrick to decide:** allow the sandboxed hidden-test run **before** Claude reads the code. The sandbox blocks network access and all writes outside a temp folder, and the AST screen runs first. Claude would then read only the failing modules. That would cut the review step, the largest recurring cost after the spec, by about two thirds. It breaks the current "review before execute" rule, so it stays off until you approve it.

## Gateway output limit (found 2027-01-01)

The gateway accepts an answer only with exactly the keys `files`, `summary`, `assumptions`, `limitations`, `suggested_tests`, each note at most 2,048 bytes (`proposal_v2.py`, `validate`). Critiques of real documents overflow the notes and fail as "invalid structure". Add to every review template: "Put the whole critique, including Missing information and Recommended experiments, inside the file. The JSON fields summary, assumptions, limitations and suggested_tests must each be one or two sentences under 300 characters." With this sentence, 3 of 3 CardEdge critiques passed first time, after 0 of 10 without it.

## When to abandon a proposal

- Invalid JSON on both attempts: abandon. Do not resubmit a bigger prompt.
- A wrong core formula (not an edge case): Claude writes that function directly. Do not send a fix brief.
- More than 2 failing hidden tests, or any crash on normal input: Claude writes it directly.
- One revision at most. A revision only helps when it is given concrete failing tests, not a critique.

## Proposed CLAUDE.md section (not active)

```markdown
## Local AI routing (proposed from M11.6; activate only after Patrick approves)
- Default: Claude implements directly. Small functions cost more to specify than to write.
- Before building a design, send the design doc to Qwen4 for critique through solpropose.py (review template);
  read the critique and verify each claim against the doc.
- Delegate code only for new files expected to exceed about 2.5k generated tokens from a spec under half that size.
  Use the specs.py pattern, write hidden tests first, review with screen.py, run the tests in the sandbox.
- No local peer review. No more than one revision. Abandon after two invalid replies or a wrong core formula.
- Keep session context lean: start each milestone in a fresh session; do not read generated code you can test instead.
```

## CardEdge division of labour

| CardEdge work | Owner |
|---|---|
| Architecture, data model, integration with the scanner app, all edits to existing files | Claude |
| Measurement math (centering, uncertainty, transforms), dataset splits, evaluation metrics | Claude, with hidden tests |
| Design docs and experiment plans | Claude writes them; Qwen4 critiques them before building |
| Large repetitive new modules (fixture generators, schema converters, report formatters) | Qwen4 proposal plus hidden tests; Claude reviews the failures |
| Runtime AI inside the product (card identification, condition suggestions) | Local models, as the app already does: product features, not development delegation |
| Physical validation on the scanner (after the USB repair) | Patrick |

## Supervised OpenCode (Patrick driving a local model directly)

For local-only work where Patrick watches every step and no cloud review is wanted: drafts, renames, docstrings, small scripts in a scratch branch, or exploring an idea. This is interactive and supervised. It is not the unattended worker.

1. Work in a separate clone or worktree, never in the checkout the live 8421 instance serves: `git worktree add ../pcs-scratch -b scratch/<topic>` (this and the following commands run on Sol).
2. `cd ../pcs-scratch && opencode`, then pick Qwen4 with `/models` (`ollama/qwen4:35b-a3b-nvfp4` for code; the configured default `ollama/qwen3.6:35b-mlx` is fine for text). For a single request: `opencode run -m ollama/qwen4:35b-a3b-nvfp4 "<request>"`.
3. Keep each request to one small change and read every diff OpenCode proposes before accepting it. Do not let it run servers, touch ports 8420 to 8424, or reach the scanner, the inventory or `~/pcs-private`.
4. Run the tests yourself (`.venv/bin/python -m pytest -q`). Bring the result to Claude as a diff for review before it goes near `dev/sol-phase0-1`.

Ollama stays on 127.0.0.1. Nothing here changes the proposal-only gateway, its validators or any service.

## To lower cloud cost regardless of routing

The biggest fixed cost found was the session floor: 60k tokens per call before any work, about 11k of it (measured in M11.7; M11.6 estimated 30k) from the global `CLAUDE.md` importing all of `STATUS.md` and `CONTEXT.md`, the rest being Claude Code's own system prompt and tool definitions. Trimming `STATUS.md` to a short current-state page, with history moved to a file that is read on demand, would cut every call in every session. That probably saves more than any delegation pattern measured here.
