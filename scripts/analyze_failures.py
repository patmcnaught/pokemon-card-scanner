#!/usr/bin/env python3
"""Categorise every non-correct result of a benchmark run (re-runs OCR stages to capture signals)."""
import collections, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services.catalog_index import CatalogIndex, norm_name, split_number
from app.services.identify_pipeline import reading_from_ocr, reading_from_ocr_japanese, name_similarity, NAME_OK
from app.services.ocr import read_lines, has_japanese

res = json.load(open(ROOT / "data/benchmark/results-final.json"))
rows = res["configs"]["ocr+llm/clean"]["rows"]
cat = CatalogIndex(ROOT / "data/catalog.db")
REPRINT = ("prize pack", "deck exclusive", "battle academy", "world championship", "trainer kit", "miscellaneous", "promo", "mcdonald", "league", "jumbo")
out, counts = [], collections.Counter()
read_lines(ROOT / "data/benchmark/images" / f"{rows[0]['product_id']}.jpg")
for r in rows:
    if r["outcome"] == "correct":
        continue
    truth = cat.get(r["product_id"])
    img = ROOT / "data/benchmark/images" / f"{r['product_id']}.jpg"
    lines = read_lines(img)
    rd = reading_from_ocr(lines)
    if truth.language == "Japanese":
        jl = read_lines(img, languages=("ja-JP", "en-US"))
        if has_japanese(jl):
            rd = reading_from_ocr_japanese(jl); rd.number = rd.number or reading_from_ocr(lines).number
    left, total = split_number(rd.number)
    num_ok = left == truth.number_left and (total == truth.number_total or not truth.number_total)
    name_ok = any(name_similarity(n, truth.name) >= NAME_OK for n in rd.names)
    same = [p for p in cat.by_number(truth.number_left, truth.number_total)
            if p.product_id != truth.product_id and name_similarity(p.name, truth.name) >= NAME_OK]
    ev = " ".join(r["evidence"])
    reasons = []
    if r["outcome"] == "false_positive":
        reasons.append("false positive: reprint/stamp" if any(k in (truth.set_name + str(r["got_set"])).lower() for k in REPRINT) else "false positive: other")
    elif not rd.number:
        reasons.append("missing collector number (OCR)")
    elif not num_ok:
        reasons.append("incorrect collector number/total (OCR)" if left != truth.number_left else "incorrect printed total (OCR)")
    elif truth.language == "Japanese" and not name_ok:
        reasons.append("Japanese name not matchable (trainer/item or OCR)")
    elif not name_ok:
        reasons.append("card name not read/matched")
    elif "printing not determinable" in ev:
        reasons.append("printing/finish ambiguity (1st Ed, reverse holo)")
    elif same:
        kinds = {("language" if p.language != truth.language else
                  "reprint/stamp/promo group" if any(k in (p.set_name + truth.set_name).lower() for k in REPRINT) else
                  "pattern/alt variant same set" if p.group_id == truth.group_id else
                  "shadowless/edition/other set") for p in same}
        reasons.append("multiple catalog entries: " + "/".join(sorted(kinds)))
    elif "corrected" in ev:
        reasons.append("digit correction held for review")
    else:
        reasons.append("other: " + ev[-80:])
    counts[reasons[0]] += 1
    out.append({"product_id": r["product_id"], "name": truth.name, "set": truth.set_name, "stratum": r["stratum"],
                "outcome": r["outcome"], "reason": reasons[0], "ocr_number": rd.number, "truth_number": truth.number,
                "ocr_names": rd.names[:3], "same_name_number": [(p.set_name, p.language) for p in same][:4],
                "printings": list(truth.printings)})
(ROOT / "data/benchmark/failure_analysis.json").write_text(json.dumps(out, indent=1))
total = sum(counts.values())
print(f"non-correct: {total} of {len(rows)}")
for k, v in counts.most_common():
    print(f"{v:3d} {100*v/total:4.0f}%  {k}")
