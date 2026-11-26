from datetime import date

from kernel.config import REPO_ROOT, Settings


def test_paths_resolve_from_repo_root():
    s = Settings(as_of=date(2026, 11, 27))
    assert s.rules_path == REPO_ROOT / "afi_data/rules/rules_draft.yaml"
    assert (s.clean_dir / "tenders_2026.json").exists()
    assert s.today() == date(2026, 11, 27)
