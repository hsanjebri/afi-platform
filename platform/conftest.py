"""Test defaults: pinned date, JSON source (no Docker needed)."""
import os

os.environ.setdefault("RASSED_AS_OF", "2026-11-27")
os.environ.setdefault("RASSED_TENDER_SOURCE", "json")
