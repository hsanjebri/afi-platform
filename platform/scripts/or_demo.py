"""Print proc_or results for tenders 10, 11 and 12 (as of RASSED_AS_OF, default 2026-11-27).

Usage: python platform/scripts/or_demo.py [--json]   (same as: rassed or-demo 10 11 12)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # platform/
os.environ.setdefault("RASSED_AS_OF", "2026-11-27")

from app.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["or-demo", "10", "11", "12", *sys.argv[1:]]))
