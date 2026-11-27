"""The session runs on a generated, labelled synthetic data set, never on the repository's own data/rassed."""
from kernel.config import REPO_ROOT, get_settings


def test_session_reads_a_generated_data_set():
    clean = get_settings().clean_dir
    assert (clean / "tenders_2026.json").is_file()
    assert (clean / "plan_2026.json").is_file()


def test_session_data_set_is_the_labelled_synthetic_one():
    data_dir = get_settings().clean_dir.parent
    assert (data_dir / "SYNTHETIC.md").is_file()
    assert data_dir.resolve() != (REPO_ROOT / "data/rassed").resolve()
