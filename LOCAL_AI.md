# Local AI

## Sol inventory (checked 2026-12-28)

Ollama 0.40.23 at 127.0.0.1:11434 (local only). No MLX-LM, no other inference servers found. 96 GB unified memory.

| Model | Disk | Capabilities (from `ollama show`) | Use here |
|---|---|---|---|
| qwen4:35b-a3b-nvfp4 | 35 GB | completion, vision, tools, thinking | Default card reader (`LOCAL_VISION_MODEL`) |
| qwen3.6:35b-mlx | 23 GB | completion, vision, tools, thinking | Alternative reader, not yet compared |
| qwen3-coder-next | 51 GB | completion, tools (no vision) | Not suitable for images |

Shared host: during this session qwen4 was resident with `size_vram` about 90 GB at 16k context, serving other workloads (`~/Homelab/ai-worker`, an hourly Codex job). Loading a second large model alongside it risks evicting those workloads, so the app defaults to the model that is already loaded, one request at a time (`OLLAMA_MAX_CONCURRENCY=1`).

## Measurement: qwen4 reading card text (2026-12-28)

Setup: 12 TCGplayer catalog product photos (4 each from Scarlet & Violet base, Brilliant Stars, Base Set), random sample, `local-id-v1` prompt, JSON schema output, think off, temperature 0, image downscaled to 1024 px. These are catalog photos, not scanner output: this shows feasibility, not scan accuracy.

| Metric | Result |
|---|---|
| Card name exact | 12/12 |
| Collector number exact string | 8/12 |
| Collector number after leading-zero normalization | 10/12 (2 misreads, both 1999 Base Set: 73 for 75, 11 for 31) |
| Set code | unreliable (returned regulation marks such as `F`, or null) |
| Latency | mean 2.3 s, max 4.7 s per card (model already loaded) |
| Invalid JSON | 0/12 |

Consequences: the set is taken from the catalog, never from the model; number plus name must agree with a catalog entry or the card goes to review (this catches both misreads, since #73 and #11 in Base Set are not Lass or Jynx). Finish (holo, reverse holo) is not decided by the model from a scan.

## Provider design (`app/services/local_vision.py`)

JSON schema passed as Ollama `format`, pydantic validation, bounded retries with backoff, timeout, process-wide concurrency cap, health check (`/api/show` must list `vision`), and `source = ollama:<model>:<prompt version>` on every result.

Not built yet: provider routing table per task, result cache, cost and latency metrics, AI dashboard (ROADMAP M2/M8).

## Recommendations (nothing downloaded)

1. Compare qwen3.6 against qwen4 on the same samples once real scans exist (no download needed).
2. Image-embedding retrieval (for example a SigLIP or CLIP model via PyTorch MPS, about 1 to 2 GB) against TCGplayer catalog images would give ranked candidates without a language model and would help with old sets where small print is hard to read. Cost: the catalog image download (tens of thousands of small images). Worth it only if M2 shows the text-plus-catalog path leaves too many cards in review.
3. A dedicated OCR engine (for example Apple Vision via a small Swift or PyObjC helper, no download) could read collector numbers faster than a 35B model. Evaluate on real scans in M2.
