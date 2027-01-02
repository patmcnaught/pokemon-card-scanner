# CardEdge integration (milestone 12: prepared, not activated)

Nothing in the application imports CardEdge. No preview or production instance runs it. Integration waits for Patrick's decision after Experiment 1 (CARDEDGE_EVALUATION.md).

## Approved design (decision 5 and brief section 16)

- **PyTorch for training only**, in `training/.venv`. The application never imports torch.
- **ONNX for distribution, OpenCV DNN for inference:** `cv2.dnn.readNetFromONNX` in the app venv (OpenCV 5.1.0). Measured in Experiment 0, the ONNX export runs in OpenCV DNN with a maximum difference from PyTorch of 1.3e-7 on real synthetic strips (target 1e-4), at 25.5 ms per card (8 strips, all CPU threads). In the evaluation workers it takes about 0.35 s per side on one thread.
- **Disabled by default:** `CARDEDGE_ENABLED=1` is required, and the model file must match a pinned SHA-256 (`infer.load` raises otherwise).
- **centering-v2 stays independent:** it is computed as before and remains the grading input until promotion. CardEdge stores a separate, versioned result (`cardedge-m0`) beside it and never overwrites it.
- **Human corrections always win:** manual guides and calibration references take precedence over both engines.
- **Conflicts stay reviewable:** when CardEdge and v2 disagree beyond their combined uncertainty, the inspector shows both sets of guides and the disagreement. Nothing is resolved automatically.
- **No automatic model promotion:** a new model file is a deliberate config change with its model card.

## What exists on the branch

| Piece | File | Notes |
|---|---|---|
| Shared outer geometry | `app/services/card_geometry.py` | extracted from centering-v2; v2 outputs bit-identical (golden test `tests/test_card_geometry.py`) |
| Strip extraction | `app/services/cardedge/strips.py` | the same code for training and inference |
| Measurement mathematics | `app/services/cardedge/geom.py` | widths, average and worst supported local centering, print tilt, cut skew, ratio uncertainty with correlation |
| Decoding, refinement, uncertainty | `app/services/cardedge/lines.py` | soft-argmax, robust line fits, AR(1) correlation inflation with a Student-t quantile, full-resolution step refinement, 4-point abstention rule |
| Inference entry point | `app/services/cardedge/infer.py` | `load(path, sha256)`, `measure_side(img, dpi, model, temperature)`; numpy and OpenCV only |

| Experiment 2 input representation | `app/services/cardedge/strips.py` (`extract_bgr`, `represent`, `REPR_CHANNELS`) | the 5-channel input (CIELAB plus lightness derivatives) for training and inference alike; CIELAB channels are bit-identical to M0's input |
| Hybrid policies | `app/services/cardedge/hybrid.py` | per-axis "fallback" and "conservative" combination with centering-v2; disagreement, wide CardEdge-only intervals and out-of-distribution sides go to review, never to measured |

These modules need only numpy and OpenCV (hybrid.py is pure Python). They are not imported by `app/main.py` or any service. `infer.measure_side` still implements Experiment 1's M0 path (CIELAB input, optional refinement). An Experiment 2 model needs its channel subset and no refinement: see CARDEDGE_EXPERIMENT_2.md section 8 before wiring one in.

**Experiment 2 status (milestone 12.1): nothing is integrated or deployed.** The selected model, F1, takes CIELAB input (`REPR_CHANNELS["lab3"]`, channels bit-identical to M0's), uses no refinement and has temperature 0.240. Its private export is `~/pcs-private/cardedge/exp2/exports/F1.onnx` (5.5 MB, the same input and output shapes as M0). An isolated preview would need:
1. an `infer` path that takes the channel subset and the Experiment 2 temperature (the M0 path is unchanged);
2. the conservative hybrid beside centering-v2, showing the source and reason of every number;
3. a separate preview instance and database (not 8420 to 8424);
4. Patrick's approval.

The hybrid's catalog full-art rule needs centering-v2's abstention reason to pass through unchanged, because it keys on the words "full-art card".

## Future steps (each needs Patrick's approval; none is part of milestone 12)

1. **Isolated preview:** a new port with its own data (for example 8425). It runs CardEdge in the low-priority grading job after centering-v2 and stores `cardedge-m0` beside v2's result. Never on 8420 to 8424.
2. **Inspector:** a third guide set with the disagreement highlighted; the Calibration tab gets CardEdge error against references and a re-run button.
3. **Model management:** model card (training commit, generator version, seeds, metrics, SHA-256) stored in `~/pcs-models/cardedge/`, with the app config pinning the hash.
4. **Promotion:** only after physical validation on the 41 unseen calibration cards against human-verified references (targets in CARDEDGE_DESIGN.md section 7).

Separate future milestones, not expanded here: reference-assisted full-art centering, CardCondition, surface inspection hardware, automated grading eligibility workflows.

## Rollback and cleanup

- **Code:** the only change to existing application code is the geometry extraction (`card_geometry.py`, and `centering.py` calling it). Reverting commit `94c8055` restores the previous `centering.py`. The golden test proves the outputs are identical either way. `app/services/cardedge/` and `training/` can be deleted without affecting the app.
- **Environment:** `rm -rf training/.venv` removes PyTorch and everything else in the training environment. The app venv was never modified.
- **Private artifacts:** everything is under `~/pcs-private/cardedge/` (datasets about 7 GB, checkpoints, exports, evaluations, replay copies). Delete that folder to remove them all. The replay scan copies are read-only copies, and the originals were never written.
- **Processes:** training and evaluation are foreground jobs that exit when done. There is no service, LaunchDaemon, schedule or open port.
