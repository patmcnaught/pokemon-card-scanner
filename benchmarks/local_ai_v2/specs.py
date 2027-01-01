"""Milestone 11.6 benchmark: eight bounded CardEdge-style tasks, one specification per task, identical for every
model. `python3 specs.py OUT_DIR` writes one gateway v2 template per (task, model) plus templates.sha256.
Nothing here imports or runs generated code."""
import hashlib, json, pathlib, sys

MODELS = {"coder": "qwen3-coder-next:latest", "qwen4": "qwen4:35b-a3b-nvfp4", "q36": "qwen3.6:35b-mlx"}

COMMON = ("Python 3.12. Standard library plus numpy only (no OpenCV, scipy or pandas). Return one complete module "
          "file. Do not read or write files, use the network, print, or use global mutable state. Do not modify "
          "arguments. Type hints on public functions. Raise exactly the exception types stated. Keep the module under "
          "100 lines where possible; no classes unless stated. Do not invent requirements; if something is "
          "ambiguous, choose the simplest reading and state it in assumptions.")


def _val(group, salt=""):
    h = hashlib.sha256(f"{salt}:{group}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64


_t3 = {g: round(_val(g), 6) for g in ("card-001", "card-002", "card-003", "card-004")}

TASKS = {
 "t1": dict(category="python_module", editable=["cardedge_bench/centering.py"],
  objective="Compute horizontal and vertical centering percentages of a trading card from its four measured border widths.",
  interfaces=("centering_percentages(left: float, right: float, top: float, bottom: float) -> dict\n"
              "  returns {'left_right': (left_pct, right_pct), 'top_bottom': (top_pct, bottom_pct), 'worst_pct': float}\n"
              "  left_pct = 100*left/(left+right); right_pct = 100 - left_pct; same for top/bottom.\n"
              "  worst_pct = the largest of the four percentages.\n"
              "format_ratio(a_pct: float, b_pct: float) -> str\n"
              "  returns 'X/Y' where X = floor(max(a_pct, b_pct) + 0.5) and Y = 100 - X (larger share always first)."),
  examples=("centering_percentages(2.0, 2.0, 3.0, 1.0) -> {'left_right': (50.0, 50.0), 'top_bottom': (75.0, 25.0), 'worst_pct': 75.0}\n"
            "centering_percentages(1.5, 2.5, 2.0, 2.0)['left_right'] -> (37.5, 62.5); worst_pct 62.5\n"
            "centering_percentages(0.0, 2.0, 1.0, 1.0)['left_right'] -> (0.0, 100.0)\n"
            "format_ratio(37.5, 62.5) -> '63/37'; format_ratio(50.0, 50.0) -> '50/50'; format_ratio(54.5, 45.5) -> '55/45'\n"
            "centering_percentages(-1, 2, 2, 2) raises ValueError; centering_percentages(0, 0, 2, 2) raises ValueError; "
            "centering_percentages(True, 2, 2, 2) raises TypeError"),
  criteria=("Units: any consistent length unit (mm or px); percentages in 0..100. Results exact to 1e-9 (no rounding in "
            "centering_percentages). Invalid input: bool or non-real-number argument -> TypeError (ints and floats are "
            "accepted); negative, NaN or infinite value -> ValueError; an axis whose two borders sum to 0 -> ValueError. "
            "format_ratio: arguments must be finite and in 0..100, else ValueError. O(1) time and memory."),
  constraints=COMMON),

 "t2": dict(category="python_module", editable=["cardedge_bench/uncertainty.py"],
  objective="Propagate border-measurement uncertainty into a centering percentage with first-order (linear) error propagation.",
  interfaces=("ratio_uncertainty(a: float, b: float, sigma_a: float, sigma_b: float) -> tuple[float, float]\n"
              "  p = 100*a/(a+b); dp/da = 100*b/(a+b)**2; dp/db = -100*a/(a+b)**2;\n"
              "  sigma_p = sqrt((dp/da*sigma_a)**2 + (dp/db*sigma_b)**2)  (a and b errors independent). Returns (p, sigma_p).\n"
              "ratio_interval(a: float, b: float, sigma_a: float, sigma_b: float, k: float = 2.0) -> tuple[float, float]\n"
              "  returns (max(0, p - k*sigma_p), min(100, p + k*sigma_p))."),
  examples=("ratio_uncertainty(2, 2, 0.1, 0.1) -> (50.0, 1.767767)\n"
            "ratio_uncertainty(3, 1, 0.1, 0.1) -> (75.0, 1.976424)\n"
            "ratio_uncertainty(3, 1, 0.2, 0.0) -> (75.0, 1.25)\n"
            "ratio_interval(3, 1, 0.1, 0.1) -> (71.047152, 78.952848)\n"
            "ratio_interval(0.1, 10, 1.0, 0.0) -> (0.0, 20.596020)   (lower bound clamped)\n"
            "ratio_uncertainty(2, 2, 0, 0) -> (50.0, 0.0)"),
  criteria=("a, b, sigma_a, sigma_b are lengths in the same unit (mm); p and sigma_p are percentage points. Tolerance 1e-6 "
            "absolute. Invalid input: negative or non-finite a, b, sigma_a or sigma_b -> ValueError; a+b == 0 -> "
            "ValueError; k negative or non-finite -> ValueError. k = 0 returns (p, p). O(1)."),
  constraints=COMMON + " Use math, not numpy, for scalars."),

 "t3": dict(category="python_module", editable=["cardedge_bench/group_split.py"],
  objective=("Split measurement records into train and validation sets deterministically by physical card group, so "
             "that every record of one physical card (front, back, rescans) lands on the same side and validation never leaks."),
  interfaces=("group_fraction(group: str, salt: str = '') -> float\n"
              "  h = hashlib.sha256(f'{salt}:{group}'.encode('utf-8')).digest(); return int.from_bytes(h[:8], 'big') / 2**64\n"
              "split_by_group(records: list[dict], group_key: str = 'group', validation_fraction: float = 0.2, salt: str = '')"
              " -> tuple[list[dict], list[dict]]\n"
              "  a record goes to validation when group_fraction(str(record[group_key]), salt) < validation_fraction, else train.\n"
              "  Returns (train, validation); each list keeps the input order; the same dict objects, not copies.\n"
              "check_no_leakage(train: list[dict], validation: list[dict], group_key: str = 'group') -> None\n"
              "  raises ValueError whose message contains the sorted list of group values present in both; returns None otherwise."),
  examples=(f"group_fraction('card-001') -> {_t3['card-001']}; group_fraction('card-002') -> {_t3['card-002']}; "
            f"group_fraction('card-003') -> {_t3['card-003']}; group_fraction('card-004') -> {_t3['card-004']} (rounded to 6 places)\n"
            "records = [{'id': 1, 'group': 'card-001'}, {'id': 2, 'group': 'card-002'}, {'id': 3, 'group': 'card-001'}]\n"
            "  split_by_group(records, validation_fraction=0.5) -> train and validation follow the fractions above, "
            "both card-001 records on the same side, order kept\n"
            "split_by_group(records, validation_fraction=0.0) -> (all records, []); validation_fraction=1.0 -> ([], all records)\n"
            "check_no_leakage([{'group': 'b'}, {'group': 'a'}], [{'group': 'a'}, {'group': 'b'}]) raises ValueError mentioning ['a', 'b']"),
  criteria=("Deterministic across runs and machines (no random, no hash()). validation_fraction outside 0..1 or not a "
            "real number -> ValueError. A record without group_key -> KeyError. Empty records -> ([], []). Do not mutate "
            "records. O(n) time, O(n) extra memory."),
  constraints=COMMON + " Use hashlib from the standard library."),

 "t4": dict(category="python_module", editable=["cardedge_bench/synthetic_border.py"],
  objective="Generate synthetic grayscale card images whose inner artwork rectangle is offset by a known amount, and measure the borders back.",
  interfaces=("synthetic_card(width_px: int, height_px: int, border_px: int, dx: int = 0, dy: int = 0, border_value: int = 255, inner_value: int = 64)"
              " -> numpy.ndarray\n"
              "  returns a uint8 array of shape (height_px, width_px) filled with border_value, with the inner rectangle "
              "filled with inner_value. Borders in pixels: left = border_px + dx, right = border_px - dx, top = border_px + dy, "
              "bottom = border_px - dy. So inner rows are [top, height_px - bottom) and columns [left, width_px - right).\n"
              "measure_borders(img: numpy.ndarray, border_value: int = 255) -> tuple[int, int, int, int]\n"
              "  returns (left, right, top, bottom): along the middle row (index height//2) and middle column (index width//2), "
              "the count of consecutive pixels equal to border_value starting from each edge."),
  examples=("synthetic_card(10, 8, 2) -> shape (8, 10); rows 0-1 and 6-7 all 255; columns 0-1 and 8-9 all 255; img[2:6, 2:8] all 64\n"
            "synthetic_card(20, 30, 5, dx=2, dy=-1) -> borders left 7, right 3, top 4, bottom 6; measure_borders(that) -> (7, 3, 4, 6)\n"
            "synthetic_card(10, 10, 2, dx=2) raises ValueError (right border would be 0)\n"
            "synthetic_card(6, 6, 3) raises ValueError (inner rectangle would be empty)"),
  criteria=("All sizes are integer pixels. Invalid input: non-int or bool sizes/offsets -> TypeError; width_px or height_px "
            "< 1, any resulting border < 1, an empty inner rectangle, or border_value/inner_value outside 0..255 or equal "
            "to each other -> ValueError. measure_borders: img must be a 2-D numpy array, else ValueError; a row or column "
            "entirely equal to border_value -> ValueError. Build the image with numpy slicing, no per-pixel Python loops; "
            "memory O(width*height) for one uint8 array."),
  constraints=COMMON),

 "t5": dict(category="python_module", editable=["cardedge_bench/transform.py"],
  objective="Rotate and translate 2-D image coordinates (x right, y down, in pixels) and invert that transform.",
  interfaces=("transform_points(points, angle_deg: float, center: tuple[float, float] = (0.0, 0.0), tx: float = 0.0, ty: float = 0.0)"
              " -> numpy.ndarray\n"
              "  points: array-like of shape (N, 2) of (x, y); N may be 0. With c = cos(angle), s = sin(angle), (cx, cy) = center:\n"
              "    x' = cx + (x - cx)*c - (y - cy)*s + tx\n    y' = cy + (x - cx)*s + (y - cy)*c + ty\n"
              "  (with y pointing down, a positive angle turns points clockwise on screen). Returns float64 array (N, 2).\n"
              "inverse_transform_points(points, angle_deg: float, center=(0.0, 0.0), tx: float = 0.0, ty: float = 0.0) -> numpy.ndarray\n"
              "  exactly undoes transform_points with the same arguments.\n"
              "affine_matrix(angle_deg: float, center=(0.0, 0.0), tx: float = 0.0, ty: float = 0.0) -> numpy.ndarray\n"
              "  the 2x3 float64 matrix M with [x', y'] = M @ [x, y, 1]."),
  examples=("transform_points([[10, 0]], 90) -> [[0, 10]]\n"
            "transform_points([[2, 1]], 180, center=(1, 1)) -> [[0, 1]]\n"
            "transform_points([[0, 0], [1, 0]], 0, tx=5, ty=-2) -> [[5, -2], [6, -2]]\n"
            "affine_matrix(90) -> [[0, -1, 0], [1, 0, 0]] (within 1e-12)\n"
            "inverse_transform_points(transform_points(P, 33, (4, 7), 2, 3), 33, (4, 7), 2, 3) -> P within 1e-9"),
  criteria=("Angles in degrees, coordinates in pixels. Tolerance 1e-9. Invalid input: points not convertible to a "
            "float array of shape (N, 2) -> ValueError; any non-finite coordinate, angle, center or translation -> "
            "ValueError. Empty input returns an array of shape (0, 2). Vectorized numpy, no per-point Python loop; O(N) "
            "memory. Do not modify the input array."),
  constraints=COMMON),

 "t6": dict(category="python_module", editable=["cardedge_bench/accuracy_report.py"],
  objective="Summarize measurement accuracy of predicted values against ground truth.",
  interfaces=("accuracy_report(predicted, truth) -> dict\n"
              "  predicted, truth: equal-length sequences of real numbers. err = predicted - truth, abs_err = |err|.\n"
              "  returns {'n': int, 'mae': mean(abs_err), 'rmse': sqrt(mean(err**2)), 'median': median(abs_err),\n"
              "           'p95': 95th percentile of abs_err with linear interpolation (numpy.percentile default method),\n"
              "           'max': max(abs_err), 'bias': mean(err)} with Python float values (n is int).\n"
              "within_tolerance(predicted, truth, tol: float) -> float\n"
              "  fraction (0..1) of items with abs_err <= tol."),
  examples=("accuracy_report([1, 2, 3], [1, 1, 1]) -> n 3, mae 1.0, rmse 1.290994, median 1.0, p95 1.9, max 2.0, bias 1.0\n"
            "accuracy_report([0.5], [1.0]) -> n 1, mae 0.5, rmse 0.5, median 0.5, p95 0.5, max 0.5, bias -0.5\n"
            "accuracy_report([1, 2, 3, 4], [2, 2, 2, 2]) -> mae 1.0, rmse 1.224745, median 1.0, p95 1.85, max 2.0, bias 0.5\n"
            "within_tolerance([1, 2, 3], [1, 1, 1], 1.0) -> 0.666667\n"
            "accuracy_report([], []) raises ValueError; accuracy_report([1, 2], [1]) raises ValueError"),
  criteria=("Values in any one unit (for centering: percentage points); results in the same unit. Tolerance 1e-9 "
            "relative. Invalid input: empty, length mismatch, non-numeric, NaN or infinite values -> ValueError; tol "
            "negative or non-finite -> ValueError. Vectorized numpy; O(n) memory."),
  constraints=COMMON),

 "t7": dict(category="python_module", editable=["cardedge_bench/duplicates.py"],
  objective="Rank duplicate-image candidates from precomputed pairwise similarity scores and group likely duplicates.",
  interfaces=("rank_candidates(pairs: list[tuple[str, str, float]], query: str, threshold: float = 0.8, top_k: int = 5)"
              " -> list[tuple[str, float]]\n"
              "  pairs are (image_a, image_b, similarity) with similarity in [0, 1]; order inside a pair does not matter.\n"
              "  Consider every pair that contains query exactly once (self pairs (q, q) are ignored). If the same two images "
              "appear more than once, keep the highest score. Keep scores >= threshold. Sort by score descending, then "
              "other image id ascending. Return at most top_k (other_id, score).\n"
              "duplicate_groups(pairs: list[tuple[str, str, float]], threshold: float = 0.8) -> list[list[str]]\n"
              "  connected components of the graph whose edges are pairs with similarity >= threshold (self pairs ignored). "
              "Only components of size >= 2. Each group sorted ascending; groups sorted by their first element."),
  examples=("P = [('a','b',0.95), ('c','a',0.85), ('a','d',0.5), ('b','a',0.97), ('a','a',1.0), ('e','f',0.9)]\n"
            "rank_candidates(P, 'a') -> [('b', 0.97), ('c', 0.85)]\n"
            "rank_candidates(P, 'a', threshold=0.0, top_k=2) -> [('b', 0.97), ('c', 0.85)]\n"
            "rank_candidates(P, 'zzz') -> []\n"
            "duplicate_groups(P) -> [['a', 'b', 'c'], ['e', 'f']]\n"
            "duplicate_groups(P, threshold=0.96) -> [['a', 'b']]\n"
            "rank_candidates([('x','y',1.2)], 'x') raises ValueError"),
  criteria=("Invalid input: any similarity not a real number, NaN, or outside [0, 1] -> ValueError (check every pair, "
            "even ones not involving query); threshold outside [0, 1] -> ValueError; top_k < 1 or not an int -> ValueError. "
            "Ties with equal score are ordered by id ascending. duplicate_groups must use union-find or BFS: O(E + V) "
            "time and memory, no O(V^2) matrix."),
  constraints=COMMON),
}

T8_DOC_PATH = pathlib.Path(__file__).with_name("t8_flawed_design.md")
TASKS["t8"] = dict(category="review", language="markdown", editable=["review/t8_critique.md"],
  source={"docs/CENTERING_PIPELINE_DESIGN.md": T8_DOC_PATH.read_text()},
  objective=("Critique this computer vision design document for technical mistakes before anyone builds it: "
             "measurement math, units, image processing, statistics, evaluation method, data leakage, memory and safety."),
  interfaces=("Report sections: Summary; Mistakes (numbered; for each: the exact claim quoted, why it is wrong, "
              "severity critical/major/minor, the fix); Missing information; Recommended experiments."),
  examples=("1. Claim: \"...\" (section 2). Wrong because ... Severity: major. Fix: ..."),
  criteria=("Every finding quotes the document. No invented numbers or features not in the document. Prefer "
            "concrete, checkable statements. Under 1,200 words."),
  constraints="Plain language. Do not rewrite the document.")


def template(task_id, model_key):
    t = dict(TASKS[task_id])
    t.setdefault("language", "python")
    t.setdefault("source", {"cardedge_bench/__init__.py": "# new standalone package; no existing code is relevant\n"})
    return {"version": 2, "context": 16384, "output": 4096, "timeout": 600, "retries": 1,
            "model": MODELS[model_key], **t}


if __name__ == "__main__":
    out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    lines = []
    for tid in TASKS:
        for mk in MODELS:
            p = out / f"{tid}-{mk}.json"
            b = json.dumps(template(tid, mk), indent=1, ensure_ascii=False).encode()
            p.write_bytes(b)
            lines.append(f"{hashlib.sha256(b).hexdigest()} {p.name}")
            print(p.name, len(b), "bytes")
    (out / "templates.sha256").write_text("\n".join(lines) + "\n")
