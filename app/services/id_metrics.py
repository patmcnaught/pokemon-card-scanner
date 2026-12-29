"""
One implementation of the identification and workflow levels used by the
benchmark reports, the dashboard and the review queues (definitions in
BENCHMARK_RESULTS.md "Definitions" and REVIEW_WORKFLOW.md).

Card-level (what the system knows, no ground truth):
  base_identity_known    name + collector number read (base_identity set)
  exact_product_known    one catalog product accepted (status matched, "printing" not in needs)
  product_family_known   accepted at family level only: edition siblings remain ("printing" in needs).
                         Never counted as fully resolved.
  exact_printing_known   exact product AND its printing (TCGplayer subtype: finish/edition) known
  finish_known           same as exact_printing_known: in the catalog the finish IS the printing subtype
  edition_known          exact product known and no edition choice remains (printing known, or the
                         product's printings do not differ by edition, e.g. 1st Edition vs Unlimited)
  identification_review  status is not matched (product unknown: candidates, search or unidentified)
  printing_only_confirmation  product accepted; only finish or edition remains ("finish"/"printing" needs)
  condition_review       condition not yet reviewed by a person (always true until reviewed: no
                         automatic condition assessment exists)
  eligible_for_draft     exact printing known AND condition reviewed
  eligible_for_approval  eligible_for_draft AND a ready draft AND a price (publishing approval is a
                         separate human step; identification confirmation never implies it)

Benchmark (with ground truth) adds correctness: a level counts as correct only
when the accepted product is the true product (family: the truth is among the
printing options).
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

EDITION_PRINTING = re.compile(r"(?i)1st edition|unlimited|shadowless")


def card_levels(status: str, needs: Iterable[str], printing: Optional[str], base_identity: Optional[dict],
                printings: Optional[Iterable[str]] = None, condition_reviewed: bool = False,
                draft_ready: bool = False, priced: bool = False) -> dict:
    needs = set(needs or [])
    matched = status == "matched"
    exact = matched and "printing" not in needs and "product" not in needs
    family = matched and "printing" in needs
    printing_known = exact and bool(printing) and "finish" not in needs
    pr = list(printings or [])
    edition_choice = sum(bool(EDITION_PRINTING.search(p)) for p in pr) > 1
    out = {
        "base_identity_known": bool(base_identity and base_identity.get("number")),
        "exact_product_known": exact,
        "product_family_known": family,
        "exact_printing_known": printing_known,
        "finish_known": printing_known,
        "edition_known": exact and (printing_known or not edition_choice),
        "identification_review": not matched,
        "printing_only_confirmation": matched and bool(needs) and needs <= {"finish", "printing"},
        "condition_review": not condition_reviewed,
    }
    out["eligible_for_draft"] = printing_known and condition_reviewed
    out["eligible_for_approval"] = out["eligible_for_draft"] and draft_ready and priced
    return out


LEVELS = ("base_identity_known", "exact_product_known", "product_family_known", "exact_printing_known",
          "finish_known", "edition_known", "identification_review", "printing_only_confirmation",
          "condition_review", "eligible_for_draft", "eligible_for_approval")


def benchmark_levels(row: dict, truth_printings: Optional[Iterable[str]] = None) -> dict:
    """Levels for one benchmark row; 'correct_*' keys require the accepted product to be the truth.
    Works on result rows from every benchmark_v2 version (fields: outcome, needs, printing_known, base_ok)."""
    status = "matched" if row["outcome"] in ("correct", "false_positive") else "review"
    lv = card_levels(status, row.get("needs") or [], "x" if row.get("printing_known") else None,
                     {"number": "x"} if row.get("base_ok") else None, truth_printings)
    ok = row["outcome"] == "correct"
    lv["base_identity_known"] = bool(row.get("base_ok"))      # benchmark: base identity read correctly
    for k in ("exact_product_known", "product_family_known", "exact_printing_known", "finish_known",
              "edition_known", "printing_only_confirmation"):
        lv["correct_" + k] = lv[k] and ok
    lv["wrong"] = row["outcome"] == "false_positive"
    return lv


def summarise_levels(rows: list[dict], printings_of=None) -> dict:
    """Counts per level. printings_of: product_id -> list of printing names (for edition_known)."""
    out = {k: 0 for k in LEVELS}
    out.update({"correct_" + k: 0 for k in ("exact_product_known", "product_family_known", "exact_printing_known",
                                           "finish_known", "edition_known", "printing_only_confirmation")})
    out["wrong"] = 0
    for r in rows:
        lv = benchmark_levels(r, printings_of(r["product_id"]) if printings_of else None)
        for k, v in lv.items():
            out[k] += bool(v)
    out["n"] = len(rows)
    return out
