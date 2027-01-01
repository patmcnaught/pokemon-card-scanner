"""Static screen of a generated module (never imports it). Prints a compact digest for human review:
imports, disallowed names, line count, and the code without docstrings or comments (ast.unparse).
usage: screen.py FILE [--code]"""
import ast, sys

ALLOWED_IMPORTS = {"math", "numbers", "hashlib", "typing", "numpy", "collections", "dataclasses", "__future__",
                   "statistics", "functools", "itertools", "operator", "collections.abc"}
FORBIDDEN = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "input", "breakpoint",
             "getattr", "setattr", "delattr", "vars", "memoryview"}


def screen(path):
    src = open(path).read()
    tree = ast.parse(src)
    bad, imports = [], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imports |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            imports.add(n.module or "")
        elif isinstance(n, ast.Name) and n.id in FORBIDDEN:
            bad.append(f"name {n.id} line {n.lineno}")
        elif isinstance(n, ast.Attribute) and n.attr.startswith("__") and n.attr != "__name__":
            bad.append(f"dunder .{n.attr} line {n.lineno}")
    bad += [f"import {i}" for i in sorted(imports - ALLOWED_IMPORTS)]
    for n in ast.walk(tree):                                 # drop docstrings
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant) \
                and isinstance(n.body[0].value.value, str):
            n.body = n.body[1:] or [ast.Pass()]
    code = ast.unparse(tree)
    return {"lines": len(src.splitlines()), "imports": sorted(imports), "flags": bad, "code": code}


if __name__ == "__main__":
    r = screen(sys.argv[1])
    print(f"# {sys.argv[1].split('/runs/')[-1]} lines={r['lines']} imports={','.join(r['imports'])} "
          f"flags={r['flags'] or 'none'}")
    if "--code" in sys.argv:
        print(r["code"])
