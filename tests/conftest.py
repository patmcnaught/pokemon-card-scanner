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
