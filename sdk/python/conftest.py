"""Test defaults for the SDK: the platform source is importable and every store is in memory."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLATFORM = HERE.parent.parent / "platform"
for path in (str(HERE), str(PLATFORM)):
    if path not in sys.path:
        sys.path.insert(0, path)

os.environ.setdefault("AUDIT_STORE", "memory")
os.environ.setdefault("DALILA_API_LIMITER", "memory")
os.environ.setdefault("DALILA_CONVERSATION_STORE", "memory")
os.environ.setdefault("EVENTS_TRANSPORT", "memory")
