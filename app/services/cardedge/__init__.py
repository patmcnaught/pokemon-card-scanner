"""CardEdge (milestone 12): learned card boundary and printed border detection.

Branch-only research code. Nothing in the application imports this package, and it needs only
numpy and OpenCV (no PyTorch). CARDEDGE_DESIGN.md and CARDEDGE_INTEGRATION.md describe it.

  geom.py     lines, intersections, the measurement mathematics (widths, ratios, local
              centering, print tilt) used for both ground truth and predictions
  strips.py   edge-strip extraction from the original scan (shared by training and inference)
  lines.py    per-column decoding, robust line fits, deterministic refinement, uncertainty
  infer.py    ONNX model loading through OpenCV DNN and the end-to-end measurement
"""
