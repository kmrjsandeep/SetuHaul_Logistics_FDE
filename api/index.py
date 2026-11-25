"""Vercel entry point: the FastAPI app, backed by Postgres (DATABASE_URL) and Redis (REDIS_URL / KV_URL)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from setuhaul.api.app import create_app  # noqa: E402

app = create_app()
