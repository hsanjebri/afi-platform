"""The CI shard split: every test file in exactly one shard, deterministic, balanced, unknown files counted."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "shard_tests.py"
spec = importlib.util.spec_from_file_location("shard_tests", SCRIPT)
shard_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shard_tests)


def test_every_real_test_file_lands_in_exactly_one_shard():
    files = shard_tests.test_files()
    assert "ops_tests/test_shard_tests.py" in files
    assert not any(f.startswith("scripts/") for f in files)
    parts = shard_tests.shards(files, {}, 4)
    flat = [f for part in parts for f in part]
    assert sorted(flat) == files and len(flat) == len(set(flat))


def test_split_is_deterministic_and_balanced():
    durations = {"a/test_1.py": 100.0, "a/test_2.py": 60.0, "b/test_3.py": 40.0, "b/test_4.py": 30.0, "c/test_5.py": 30.0}
    files = sorted(durations)
    first = shard_tests.shards(files, durations, 2)
    assert first == shard_tests.shards(list(reversed(files)), durations, 2)
    loads = [sum(durations[f] for f in part) for part in first]
    assert loads == [130.0, 130.0]


def test_unknown_file_counts_as_the_mean_and_bad_total_is_refused():
    durations = {"x/test_a.py": 10.0, "x/test_b.py": 30.0}
    parts = shard_tests.shards(["x/test_a.py", "x/test_b.py", "x/test_new.py"], durations, 2)
    assert parts == [["x/test_b.py"], ["x/test_a.py", "x/test_new.py"]]  # new file weighs 20 s
    with pytest.raises(ValueError):
        shard_tests.shards(["x/test_a.py"], durations, 0)
    assert shard_tests.main(["4", "5"]) == 2
