# Local AI

## Milestone 4 (2026-12-28)

- **Model cleanup (authorized):** before removal, searched `~/Homelab`, `~/ai-platform`, `~/Projects`, `~/ai-platform-workers`, LaunchDaemons, LaunchAgents and shell profiles for `gemma3` and `qwen3-vl:30b`: the only reference was a status note. Ollama had nothing loaded. `ollama rm qwen3-vl:30b gemma3:27b` reclaimed **36.1 GB** (free disk +36,141,456 KB; `~/.ollama/models` 166.0 GB to 129.8 GB). Kept: qwen4:35b-a3b-nvfp4 (reader, first chooser), qwen3-vl:32b (escalation), qwen3.6:35b-mlx and qwen3-coder-next (coding agents).
- **Processing modes** (Settings, `PUT /api/settings/processing`, env `PROCESSING_MODE`): Fast = no escalation; Balanced = qwen3-vl:32b escalation when qwen4's choice is not accepted (default); Thorough = Balanced plus a second pass on unresolved cards. The acceptance gate is identical in all modes. Benchmarks in BENCHMARK_RESULTS.md.
- **Status:** `GET /api/ai/status` reports the mode, models (installed, loaded, resident size from Ollama `/api/ps`), escalation count and rate, average recognition time, queue depth, throughput and ETA; cloud spend is always $0 (cloud inference disabled).
- No new models pulled; no general model comparison (the brief asks for one only against a specific failure category).

## Sol inventory (checked 2026-12-28)

Ollama 0.40.23 at 127.0.0.1:11434 (local only). No MLX-LM, no other inference servers found. 96 GB unified memory.

| Model | Disk | Capabilities (from `ollama show`) | Use here |
|---|---|---|---|
| qwen4:35b-a3b-nvfp4 | 35 GB | completion, vision, tools, thinking | Default card reader (`LOCAL_VISION_MODEL`) |
| qwen3.6:35b-mlx | 23 GB | completion, vision, tools, thinking | Alternative reader, not yet compared |
| qwen3-coder-next | 51 GB | completion, tools (no vision) | Not suitable for images |
| qwen3-vl:32b (pulled 2026-12-28) | 20 GB | completion, vision, tools, thinking | Escalation chooser for unresolved candidates (`ESCALATE_MODEL`) |
| qwen3-vl:30b (pulled 2026-12-28) | 19 GB | completion, vision, tools, thinking | Evaluated; not used (more wrong choices) |
| gemma3:27b (pulled 2026-12-28) | 17 GB | completion, vision | Evaluated; not used (most wrong choices) |

Shared host: during this session qwen4 was resident with `size_vram` about 90 GB at 16k context, serving other workloads (`~/Homelab/ai-worker`, an hourly Codex job). Loading a second large model alongside it risks evicting those workloads, so the app defaults to the model that is already loaded, one request at a time (`OLLAMA_MAX_CONCURRENCY=1`).

## Identification benchmark (2026-12-28, `scripts/benchmark_id.py`)

133 TCGplayer catalog images, stratified, ground truth = TCGplayer productId. Each image is run as-is ("clean") and as a simulated scan (placed on a scanner background, skewed, blurred, colour-shifted, JPEG 82). **These are catalog photos, not fi-7160 scans: treat the numbers as a software baseline, not as scan accuracy.** Visual catalog comparison was disabled (the test image is the catalog image). Results in `data/benchmark/results-*.json` (gitignored).

Outcome definitions: *correct* = auto-matched to the exact productId; *false positive* = auto-matched to a different product (inventory would be wrong); *uncertain* = sent to review with ranked candidates (preferred over a false positive).

| Configuration | Correct (clean / sim) | False positives (clean / sim) | Uncertain | Truth among candidates | Mean time |
|---|---|---|---|---|---|
| Apple Vision OCR + catalog | 60 / 59 | 1 / 1 (both low value) | 72 / 73 | 119 / 116 | 0.13 s |
| OCR + catalog + qwen4 fallback (and high-value cross-check) | **67 / 66** | 1 / 1 (both low value) | 65 / 66 | 125 / 125 | 0.44 to 0.51 s |
| qwen4 reader + catalog (no OCR) | 61 / 60 | 1 / 1 (low value) | 71 / 72 | 121 / 123 | 0.54 s |

The qwen4-only row is from the run before the digit-correction restriction; the other rows are final.

Correct auto-matches by category (OCR + qwen4, clean): modern SV 12/21, SWSH 14/16, SM/XY/BW 7/12, secret/full art 9/12, holo rare 6/8, Pikachu look-alikes 5/8, trainers 3/8, energy 1/6, EX/DP/HGSS 2/10, WOTC vintage 2/16, Japanese 6/16.

The only false positive in all configurations: a Battle Academy 2022 stamped reprint auto-matched to its Fusion Strike original (both under $2; flagged "stamped/reprint variant not ruled out"). An earlier non-low-value false positive (a World Championship deck reprint "corrected" by one digit to the original) led to the rule that digit corrections never auto-match above `LOW_VALUE_USD`.

Why most uncertain results are correct behaviour, not misses:
- Same name, number and total in several products: Prismatic Evolutions Poké Ball / Master Ball pattern reverse holos, Base Set vs Shadowless, English vs Japanese 151, stamped promos.
- Printing not decidable from the image with a material price difference: 1st Edition vs Unlimited, Normal vs Reverse Holo (vintage and EX era especially).
- Japanese trainer names (the species name table only covers Pokémon) and basic energy without numbers.

What helped, measured on the same samples (OCR-only, clean): baseline 53 correct; reading OCR from the original instead of a bad crop, enlarged bottom-strip OCR for small print and low-value tie rules: 61; Japanese OCR pass + PokeAPI species names: 61 with Japanese 0 to 6; qwen4 as fallback: 67. OCR, targeted crops and catalog logic delivered most of the gain before any model was needed; qwen4 alone reads Japanese worse (0/16) because its names must still match English catalog names.

## Model comparison status

- qwen4:35b-a3b-nvfp4 (vision): measured above.
- qwen3.6:35b-mlx (vision): **not run**. During the session qwen4 was resident at 75 GB (262k default context, loaded by this app before the fix below), so loading qwen3.6 alongside would have risked evicting other Sol workloads. Rerun `scripts/benchmark_id.py run --configs llm --model qwen3.6:35b-mlx` when Sol is idle.
- qwen3-coder-next: no vision capability; not applicable.

Memory finding: without `num_ctx`, Ollama loads qwen4 at its 262k default context (~75 GB resident on Sol). The provider now sends `num_ctx` 8192 (`OLLAMA_NUM_CTX`), enough for one card image and the schema.

## Provider design (`app/services/local_vision.py`)

JSON schema passed as Ollama `format`, pydantic validation, bounded retries with backoff, timeout, process-wide concurrency cap, health check (`/api/show` must list `vision`), and `source = ollama:<model>:<prompt version>` on every result.

Primary reader is Apple Vision OCR (`app/services/ocr.py`, about 0.06 s per pass, built into macOS, no download). qwen4 is called only when OCR plus catalog cannot decide, or to cross-check cards above `ID_HIGH_VALUE_USD` (default $20); a disagreement sends the card to review. Cloud inference stays disabled.

Not built yet: per-task provider routing table, result cache, AI dashboard (ROADMAP).

## Recommendations (nothing downloaded)

1. Compare qwen3.6 against qwen4 on the same samples once real scans exist (no download needed).
2. Image-embedding retrieval (for example a SigLIP or CLIP model via PyTorch MPS, about 1 to 2 GB) against TCGplayer catalog images would give ranked candidates without a language model and would help with old sets where small print is hard to read. Cost: the catalog image download (tens of thousands of small images). Worth it only if M2 shows the text-plus-catalog path leaves too many cards in review.
3. Done: Apple Vision OCR via PyObjC is now the primary reader (40x faster than qwen4 per card).
4. First real-scan benchmark after the physical test: rerun the benchmark harness on manually verified fi-7160 scans; until then all accuracy figures are catalog-photo baselines.


## Milestone 3: models for constrained candidate choice

Measured on the same 147 hard calibration pools (BENCHMARK_RESULTS.md): qwen3-vl:32b right 96 / wrong 9 / cannot tell 42 at 16 s per call; qwen4 83 / 32 / 32 at 0.6 s; qwen3.6 85 / 39 / 23; qwen3-vl:30b 87 / 27 / 33 at 6 s; gemma3:27b 84 / 40 / 23 at 2.4 s. Production uses qwen4 first and escalates to qwen3-vl:32b only when qwen4's choice is not accepted (11.6% of cards on test3). No model answer is ever accepted alone: it must agree with the visual winner, or both models must agree and both visual engines rank that candidate first.

Memory: with `num_ctx` 8192 qwen4 is resident at about 32 GB (75 GB at the 262k default); qwen3-vl:32b at 22.7 GB. Both fit together on Sol. Loading qwen3.6 alongside an externally loaded 67 GB qwen4 caused Ollama to unload that qwen4 instance during one experiment; later experiments loaded one model at a time and unloaded it afterwards.

Throughput: qwen3-vl:32b is compute-bound (17.3 s sequential, 14.6 s effective at 2 concurrent requests, no gain at 4); per-model request caps are configurable (`ESCALATE_CONCURRENCY`, default 2). Smaller images (768 px) did not speed it up and reduced accuracy slightly.

Not evaluated: qwen2.5vl:72b (48.7 GB download), llama3.2-vision:90b, llama4:scout; CLIP/OpenCLIP/DINOv2/SigLIP embeddings (PyTorch install plus model download; the built-in Apple feature print and SIFT were used instead).
