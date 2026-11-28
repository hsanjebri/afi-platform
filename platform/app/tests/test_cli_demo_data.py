"""`rassed demo-data` (#44): built from the session's synthetic set."""
from app.cli import main


def test_demo_data_command(tmp_path, capsys):
    assert main(["demo-data", "--out", str(tmp_path / "d")]) == 0
    out = capsys.readouterr().out
    assert "Ne pas versionner" in out and "titulaire(s) remplacé(s)" in out
    assert (tmp_path / "d" / "DEMO.md").exists()
    assert main(["demo-data", "--out", str(tmp_path / "d")]) == 2          # never overwrites
    assert "overwrite" in capsys.readouterr().err
