from datetime import date

from kernel.config import REPO_ROOT, Settings


def test_paths_resolve_from_repo_root():
    s = Settings(as_of=date(2026, 11, 27), data_dir="afi_data", rules_file="afi_data/rules/rules_draft.yaml")
    assert s.rules_path == REPO_ROOT / "afi_data/rules/rules_draft.yaml"
    assert s.rules_path.exists()  # rule catalogue is tracked in git
    assert s.clean_dir == REPO_ROOT / "afi_data/clean"
    assert s.today() == date(2026, 11, 27)
