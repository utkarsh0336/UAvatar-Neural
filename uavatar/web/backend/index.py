"""Vercel entry point for the hosted account API."""
import os

os.environ["UAVATAR_ENV"] = "production"
os.environ["UAVATAR_RUNTIME_MODE"] = "accounts"

from app.main import app  # noqa: E402
