"""CardEdge training, evaluation and tooling (milestone 12). Runs in the isolated training venv
(training/.venv, training/requirements.lock), never in the application venv.

The application package app/services/__init__.py imports the web stack (httpx, pydantic, ...).
Training needs only the numpy/OpenCV geometry modules, so a bare namespace for app.services is
registered here when the real package is not already loaded: the modules are the same files the
application runs, without the web dependencies."""

import pathlib
import sys
import types

_ROOT = pathlib.Path(__file__).resolve().parents[2]
if "app.services" not in sys.modules:
    for name, path in (("app", _ROOT / "app"), ("app.services", _ROOT / "app" / "services")):
        if name not in sys.modules:
            m = types.ModuleType(name)
            m.__path__ = [str(path)]
            sys.modules[name] = m
