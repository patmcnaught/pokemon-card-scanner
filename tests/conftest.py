import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Never touch real services from tests.
os.environ.setdefault("CLOUD_AI_ENABLED", "false")
os.environ.pop("ANTHROPIC_API_KEY", None)
for k in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_REFRESH_TOKEN"):
    os.environ.pop(k, None)
os.environ.setdefault("PROCESSING_ENABLED", "false")  # tests start their own queues
# The shared database handle (get_database) never opens a real file from tests: tests that need
# one patch it; anything else lands in a throwaway database.
import tempfile as _tempfile  # noqa: E402
os.environ["SCANNER_DB_PATH"] = str(Path(_tempfile.mkdtemp(prefix="pcs-tests-")) / "scanner.db")
# Synthetic tests never load the private anniversary-stamp templates (hermetic and fast);
# the physical fixture tests pass a detector built from the real templates explicitly.
os.environ["STAMP_TEMPLATES_DIR"] = str(Path(__file__).resolve().parent / "_no_stamp_templates")
# Same for the Basic Energy reference glyphs (built from catalog images, outside Git).
os.environ["ENERGY_GLYPHS"] = str(Path(__file__).resolve().parent / "_no_energy_glyphs.npz")
