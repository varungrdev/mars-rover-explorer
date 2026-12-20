"""Vercel entry point: exposes the FastAPI app as a Python serverless function.

vercel.json rewrites every request to this function; FastAPI then routes it
(web page, /static files, /api/*) exactly as it does locally.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402,F401
