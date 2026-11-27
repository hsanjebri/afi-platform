from datetime import date

from kernel.config import REPO_ROOT, Settings


def test_paths_resolve_from_repo_root():
    s = Settings(as_of=date(2026, 11, 27), data_dir="data/rassed",
                 rules_file="data/rassed/rules/rules_draft.yaml")
    assert s.rules_path == REPO_ROOT / "data/rassed/rules/rules_draft.yaml"
    assert s.rules_path.exists()  # rule catalogue is tracked in git
    assert s.clean_dir == REPO_ROOT / "data/rassed/clean"
    assert s.today() == date(2026, 11, 27)


def test_shared_env_names_and_driver(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db:5432/x")
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/1")
    monkeypatch.setenv("RASSED_AS_OF", "")
    s = Settings()
    assert s.database_url == "postgresql+psycopg://u:p@db:5432/x"
    assert s.redis_url == "redis://cache:6379/1"
    assert s.as_of is None
