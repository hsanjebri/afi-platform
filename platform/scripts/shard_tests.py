"""Split the platform test files into N shards of similar duration, for parallel CI jobs.

Usage, from platform/:  python scripts/shard_tests.py <total> <index>   (index is 1-based)
Prints the test files of that shard, one per line. Every test file pytest would collect (test_*.py or *_test.py,
outside scripts/, dot directories and *.egg-info) lands in exactly one shard. Durations come from
scripts/test_durations.json (seconds per file, measured on CI); a file missing from it counts as the mean.
The assignment is deterministic: largest file first, into the shard with the least time so far, ties by index.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DURATIONS = Path(__file__).with_name("test_durations.json")
SKIPPED_DIRS = {"scripts", "__pycache__", "node_modules"}


def test_files(root: Path = ROOT) -> list[str]:
    """Every test file under `root`, as a posix path relative to it, sorted."""
    found = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root)
        if any(p in SKIPPED_DIRS or p.startswith(".") or p.endswith(".egg-info") for p in rel.parts[:-1]):
            continue
        if path.name.startswith("test_") or path.name.endswith("_test.py"):
            found.append(rel.as_posix())
    return sorted(found)


def shards(files: list[str], durations: dict[str, float], total: int) -> list[list[str]]:
    """`files` split into `total` lists of similar summed duration; each file in exactly one list."""
    if total < 1:
        raise ValueError("total must be at least 1")
    known = [durations[f] for f in files if f in durations]
    default = sum(known) / len(known) if known else 1.0
    weight = {f: durations.get(f, default) for f in files}
    load = [0.0] * total
    out: list[list[str]] = [[] for _ in range(total)]
    for f in sorted(files, key=lambda f: (-weight[f], f)):
        i = min(range(total), key=lambda k: (load[k], k))
        out[i].append(f)
        load[i] += weight[f]
    return [sorted(s) for s in out]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    total, index = int(argv[0]), int(argv[1])
    if not 1 <= index <= total:
        print("index must be between 1 and total", file=sys.stderr)
        return 2
    durations = json.loads(DURATIONS.read_text(encoding="utf-8")) if DURATIONS.exists() else {}
    print("\n".join(shards(test_files(), durations, total)[index - 1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
