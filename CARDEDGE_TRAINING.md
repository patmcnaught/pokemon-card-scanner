# CardEdge training (milestone 12, Experiments 0 and 1)

All figures are measured on sol (Mac Studio M5 Ultra, 36 cores, 96 GB unified memory) on 2027-01-01.

## Environment

- **Isolated venv** `training/.venv` (uv, Python 3.12.16). The full pinned list is in `training/requirements.lock` (29 packages). Key versions: torch 2.16.0 (MPS available), onnx 1.24.0, opencv-python-headless 5.1.0.95 (the same OpenCV as the app venv), numpy 2.5.5, pillow 12.3.0, matplotlib, pytest.
- The application venv was not changed. The training package imports only the numpy and OpenCV modules of `app/services` (a namespace stub in `training/cardedge/__init__.py` skips the app's web-stack `__init__`).
- Recreate it: `cd training && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.lock`.
- No pretrained weights were downloaded. The network starts from PyTorch's default random initialisation with `torch.manual_seed(0)`.

## Experiment 0 results

| Check | Result |
|---|---|
| Shared geometry | `card_geometry.py` extracted; centering-v2 is bit-identical on 16 synthetic sides (committed golden file), 88 development sides and 36 M10 sides; app suite 555 passed, 4 skipped |
| Truth and transforms | 12 truth tests: transforms round trip below 5e-5 mm (target 0.005 mm); rendered edges within 0.01 mm of the truth lines (rasterisation); production geometry within 0.1 mm (detector) |
| Uncertainty (brief 7D) | ratio propagation with correlation matches Monte Carlo within 2%; correlated column noise: i.i.d. least squares covers only 30 to 56% at AR(1) correlation 0.3 to 0.9, the corrected fit covers 91 to 96% up to 0.7 and 87 to 89% at 0.85 to 0.9 (`~/pcs-private/cardedge/diagnostics/uncertainty_mc.txt`) |
| Dataset isolation | audit pass (CARDEDGE_DATASET.md) |
| Model | 1,380,579 trainable parameters, 5.52 MB fp32; shapes, masking, gradients to every parameter, finite losses, eval-mode batch independence (1e-5), bit reproducibility (7 tests) |
| Hardware | MPS training: 635 strips/s at batch 16, **674 at 32**, 533 at 64, 497 at 128 (driver memory 2.2, 3.3, 6.5, 13.0 GB). CPU training at batch 32: 56 strips/s. No operation needed the CPU fallback (`PYTORCH_ENABLE_MPS_FALLBACK=0`) |
| Generation | 0.68 s per side on one core (half rendering, half production geometry); 8/16/24/30 workers: 35/66/89/106 strips/s in a short test |
| Inference | one card (8 strips): PyTorch CPU 48 ms, MPS 3.1 ms, OpenCV DNN (ONNX) 25 ms with all threads, about 0.35 s per side on one thread |
| ONNX | opset 17, batch norm folded by OpenCV; OpenCV DNN against PyTorch: 1.3e-7 untrained, **2.3e-5 trained** (target 1e-4); no compatibility change needed |
| Overfit check | 64 fixed sides, 1,200 steps: loss 5.73 to 2.79 (the classification floor is the entropy of the smoothed target), line error 0.51 to 0.002 mm, ratio MAE 0.068 to 0.013 points, full-art sides abstain, no non-finite values |

## Experiment 1 configuration (as approved)

AdamW, learning rate 1e-3, 500 linear warm-up steps, then cosine decay to 0, weight decay 1e-4, batch 32 strips, 25,000 steps = **800,000 strips** (no change to batch or exposure). Loss weights cls 1, reg 1, line 2, vis 0.2, with reg and line ramped over the first 2,500 steps. Gradient norm clipped at 10 (NaN protection; never binding in the logs). Validation every 3,125 steps (100,000 strips) on the 2,000 stored validation sides. Best checkpoint by validation loss. Seed 0. 31 data workers. The configuration snapshot with commit `8186052` (clean tree) is in `~/pcs-private/cardedge/experiments/exp1/config.json`.

## Experiment 1 run

- **Launches:** the first launch (commit `76c217c`) stalled at step 900. PyTorch's default shared-memory tensor transfer on macOS (`torch_shm_manager`) blocked the main process, throughput fell to 23 strips/s, and the shared segments pushed free memory from 90% to 37%. It was stopped gracefully at step 1003 (`last.pt` saved) and archived as `exp1-aborted-shm-stall`. The data loader now passes numpy batches over the worker pipes. Stopping also orphaned 7 workers, fixed by explicit child termination. The run restarted **from scratch with the same seed**, and its losses matched the first launch step for step (6.5857 at step 100, 3.4884 at step 200), which confirms determinism.
- **Duration:** 19:47:50 to 21:40:14, **1 h 52 min** for 25,000 steps, including 8 validations of about 14 s each.
- **Throughput:** mean 124 strips/s (median 128, 5th percentile 104). The main process waited for data 71% of the time: training is bound by procedural generation (31 workers at about 1 s per side), not by the GPU (about 674 strips/s available).
- **Training stream:** 201,500 sides rendered. The production geometry abstained on 2,423 (1.2%; these include the deliberate image-clip negatives), which were skipped and counted. No side index was used twice.
- **Stability:** 0 non-finite losses, no memory-pressure pauses. After the first minutes, free memory stayed at 86 to 87%, with 43% only at the start while the aborted run's leak was being released. MPS driver memory peaked at 4.4 GB; the 31 workers used about 35 GB (1.1 GB each at peak rendering). No thermal warnings (`pmset -g therm`). Ollama and the 8424 preview kept running.

| Step | Strips | Val loss | Coverage | MAE (pts) | p95 (pts) | Conf. wrong | False meas. |
|---|---|---|---|---|---|---|---|
| 3,125 | 100k | 2.8450 | 96.7% | 0.090 | 0.225 | 25 | 20 |
| 6,250 | 200k | 2.8016 | 97.4% | 0.066 | 0.143 | 12 | 8 |
| 9,375 | 300k | 2.7948 | 97.3% | 0.049 | 0.130 | 11 | 8 |
| 12,500 | 400k | 2.7910 | 97.3% | 0.037 | 0.097 | 9 | 6 |
| 15,625 | 500k | 2.7815 | 97.7% | 0.035 | 0.109 | 8 | 7 |
| 18,750 | 600k | 2.7883 | 97.0% | 0.030 | 0.077 | 10 | 7 |
| 21,875 | 700k | 2.7919 | 97.1% | 0.024 | 0.070 | 7 | 6 |
| 25,000 | 800k | **2.7785** | 97.4% | 0.025 | 0.069 | 8 | 6 |

In-training validation uses network lines (no refinement) at T = 1 and the decoding rules loaded when training started. The three rules added at step 3,125 (CARDEDGE_EVALUATION.md section 2) are not in these rows. Best checkpoint: step 25,000 (= final).

## Artifacts (private, not in Git)

| What | Where |
|---|---|
| Checkpoints | `~/pcs-private/cardedge/checkpoints/exp1/` (`best.pt` = `final.pt` = step 25,000; `last.pt`; `step_005000.pt` to `step_025000.pt`); `exp1-aborted-shm-stall/` (step 1003) and `overfit-check/` |
| ONNX export | `~/pcs-private/cardedge/exports/exp1-best.onnx`, SHA-256 `7e46c8035bdf52ba64b522df7d416b529bb76450d219b3e812e0604847e17744` |
| Logs and histories | `~/pcs-private/cardedge/experiments/exp1/` (`log.txt`, `history.jsonl`, `config.json`, worker stream counts) |
| Datasets | `~/pcs-private/cardedge/datasets/` (validation strips 6.9 GB, overfit set), `manifests/` |

## Reproduction

```
cd ~/Projects/pcs-cardedge
(cd training && .venv/bin/python -m pytest -q)                          # 30 tests
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.bench --out ~/pcs-private/cardedge/diagnostics/bench.json
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset build --set val --out ~/pcs-private/cardedge/datasets/val
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train --name overfit-check --fixed ~/pcs-private/cardedge/datasets/overfit \
    --steps 1200 --warmup 100 --val-set ~/pcs-private/cardedge/datasets/overfit --val-sides 64 --val-every-strips 9600
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train --name exp1 --workers 31      # 25,000 steps, about 2 h
~/pcs-private/cardedge/run_exp1_eval.sh                                   # export, calibration, evaluation, replay, report
```

Stop a run with Ctrl-C or `touch ~/pcs-private/cardedge/experiments/NAME/STOP` (saves `last.pt`), then continue with `--resume`. A resumed data stream starts at a new index range, so no side is reused.

# Experiment 2 training (milestone 12.1)

Same venv, hardware and optimiser configuration as Experiment 1 (AdamW 1e-3, 500 warm-up steps, cosine to 0, weight decay 1e-4, batch 32, loss weights cls 1, reg 1, line 2, vis 0.2, position losses ramped over the first 10%, gradient clip 10). What changed:
- **Generator v2:** `synth2.py`, 0.76 s per side on one core.
- **Shared representation:** `strips.represent`, 5 channels in float16 between processes.
- **One stream for several candidates:** `train2.py` trains them on identical batches.
- **Validation:** on the stored val2 set (1,000 v2 sides) and on the real development strips (monitoring only).
- **Best checkpoint:** by val2 loss.

| Run | Models (input, context) | Steps each | Data stream | Wall time | Throughput | Notes |
|---|---|---|---|---|---|---|
| `exp2-screen` | M1 lab3, M2 lum1, M3 geo3, M4 labgeo5 (M0 context) | 6,250 (200,000 strips) | data seed 0 | 42 min for all four | about 100 strips/s (GPU-bound, 4 models) | commit `854c818`; best = final for all |
| `exp2-screen-m5` | M5 labgeo5, wide context (2,364,963 parameters) | 6,250 | data seed 0 (same batches as M1 to M4) | 35 min | data-bound | exploratory; commit `d37e5fa` (training code identical to `854c818`) |
| `exp2-full` | M4 labgeo5 and M1 lab3 (Stage 2) | 25,000 (800,000 strips) | data seed 0 | 2 h 37 min for both | 80 to 100 strips/s (data-bound) | commit `c33a16d`; best = final; 10 to 15 min lost to a Qwen4 job |
| `exp2-seed` | M1 lab3 (Stage 3 replicate of the winner) | 25,000 | data seed 1, init seed 1 | 2 h 21 min | 90 to 106 strips/s (data-bound) | commit `3a32d2e` (code identical to `c33a16d` apart from report tools); best = final; independent initialisation and data |

**Training time used: 6.2 hours of the 14-hour budget** (screening 0.69 h, M5 0.60 h, Stage 2 2.60 h, Stage 3 2.35 h), all on Sol's MPS GPU with CPU data generation. Evaluation, export and analysis took about 1.5 hours more. No cloud or paid compute.

Resource use during the screening: MPS driver memory 4.4 GB, system free memory 69 to 89% (Ollama idle; Qwen4 unloaded after the critiques), 31 data workers, no thermal warning, no memory-pressure pause, 0 non-finite losses. Checkpoints: `~/pcs-private/cardedge/exp2/checkpoints/<run>/<model>/` (`best.pt`, `final.pt`, `last.pt`, one `step_XXXXXX.pt` per validation). Histories: `~/pcs-private/cardedge/exp2/experiments/<run>/history.jsonl`. Registry: `~/pcs-private/cardedge/exp2/registry/registry.json`.

Reproduction:
```
cd ~/Projects/pcs-cardedge
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset2 audit --out ~/pcs-private/cardedge/exp2/datasets/audit.json
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset2 build --set val2 --out ~/pcs-private/cardedge/exp2/datasets/val2
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.forensics extract && ... extract-real32      # real strips (private)
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.train2 --name exp2-screen --models M1:lab3,M2:lum1,M3:geo3,M4:labgeo5 --steps 6250
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.prepare2 --out ~/pcs-private/cardedge/exp2/models.json M4=<ckpt> ...
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.evaluate2 synth|real --models ... --names ... --sets ... --out ...
```
Stop with Ctrl-C or `touch ~/pcs-private/cardedge/exp2/experiments/NAME/STOP`; continue with `--resume`.
