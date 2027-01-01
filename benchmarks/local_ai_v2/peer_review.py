"""Stage B and C templates for the local peer review experiment (pre-registered tasks t2, t4, t5, t7).
  peer_review.py critique TASK PROPOSAL.py OUT.json   -> Qwen4 critiques Coder's proposal against the spec
  peer_review.py revise TASK PROPOSAL.py CRITIQUE.md OUT.json -> Coder revises once using the critique
Neither stage approves anything; both outputs stay untrusted proposals."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import specs

FIELDS = ("objective", "interfaces", "examples", "criteria", "constraints")


def spec_text(t):
    return "\n\n".join(f"## {k}\n{t[k]}" for k in FIELDS)


def critique(task, proposal, out):
    t = specs.TASKS[task]
    name = t["editable"][0]
    tpl = {"version": 2, "context": 16384, "output": 4096, "timeout": 600, "retries": 1,
           "model": specs.MODELS["qwen4"], "category": "review", "language": "markdown",
           "editable": [f"review/{task}_peer_critique.md"],
           "source": {"SPEC.md": spec_text(t), name: pathlib.Path(proposal).read_text()},
           "objective": (f"Check the proposed {name} against SPEC.md, requirement by requirement, as a strict reviewer. "
                         "Find concrete defects only: wrong math, wrong return shape or type, wrong exception type, "
                         "missing validation, boundary cases that fail, spec examples that would not reproduce, loops "
                         "or memory use the spec forbids, invented requirements."),
           "interfaces": ("Sections: Verdict (one line: no defects found / defects found); Defects (numbered; each: "
                          "the spec requirement quoted, the code line quoted, a concrete input that fails, expected vs "
                          "actual result, the fix); Not checked."),
           "examples": "1. Spec: \"k negative ... -> ValueError\". Code: `k = float(k)` with no check. Input ratio_interval(3, 1, 0.1, 0.1, k=-1) returns (78.9, 71.0) instead of raising. Fix: raise ValueError when k < 0.",
           "criteria": ("Report only defects you can show with a concrete input traced through the quoted code. Do not "
                        "report style preferences. If you are unsure, put it under Not checked. Do not approve the code; "
                        "an empty Defects list is not an approval. Under 800 words."),
           "constraints": "Plain language. Do not rewrite the module."}
    pathlib.Path(out).write_text(json.dumps(tpl, indent=1, ensure_ascii=False))


def revise(task, proposal, crit, out):
    t = specs.TASKS[task]
    name = t["editable"][0]
    tpl = specs.template(task, "coder")
    tpl["source"] = {name.replace(".py", "_previous.py"): pathlib.Path(proposal).read_text(),
                     "review/peer_critique.md": pathlib.Path(crit).read_text()}
    tpl["objective"] = (t["objective"] + " Revise the previous proposal (source) once. A reviewer's critique is attached; "
                        "it may be wrong. Fix only the defects that are real against this specification, keep correct "
                        "code unchanged, and list in limitations each critique point you rejected and why.")
    pathlib.Path(out).write_text(json.dumps(tpl, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    {"critique": critique, "revise": revise}[sys.argv[1]](*sys.argv[2:])
