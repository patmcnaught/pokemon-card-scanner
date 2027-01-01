"""Hidden acceptance tests. IMPL_DIR points at a folder holding the implementation modules (the Claude reference by
default). Files are named check_*.py so the application's pytest run never collects them."""
import importlib.util, os, pathlib
import pytest

IMPL = pathlib.Path(os.environ.get("IMPL_DIR", pathlib.Path(__file__).parent.parent / "reference"))


def load(name):
    path = IMPL / f"{name}.py"
    if not path.exists():
        pytest.skip(f"no {name}.py in {IMPL}")
    spec = importlib.util.spec_from_file_location(f"impl_{name}", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
