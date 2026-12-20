"""Pre-download the AI super-resolution models (otherwise fetched on first enhance)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.enhancer import MODEL_URLS, ensure_model  # noqa: E402

for name in MODEL_URLS:
    path = ensure_model(name)
    print(f"{name}: {path or 'FAILED'}")
