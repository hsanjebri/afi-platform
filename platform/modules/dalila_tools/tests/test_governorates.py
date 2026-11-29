"""Governorate names (#218): the shipped file covers the dump's 24 codes, and a bad file is refused whole."""
import pytest

from modules.dalila_tools import contract as tools
from modules.dalila_tools import governorates
from modules.dalila_tools.models import ConfigError


def test_the_24_codes_of_the_dump_are_named_and_to_confirm():
    names = tools.governorate_names()
    assert sorted(names) == list(range(1, 25))
    assert all(n.status == "to_confirm" for n in names.values())
    assert (names[20].name_fr, names[20].name_ar) == ("Sfax", "صفاقس")
    assert (names[21].name_fr, names[21].name_ar) == ("Sousse", "سوسة")
    assert (names[3].name_fr, names[10].name_ar) == ("Ben Arous", "القيروان")
    assert len({n.name_fr for n in names.values()}) == 24 and len({n.name_ar for n in names.values()}) == 24


def test_a_copy_is_returned():
    tools.governorate_names().clear()
    assert len(tools.governorate_names()) == 24


def _file(tmp_path, body):
    path = tmp_path / "g.yaml"
    path.write_text(body, encoding="utf-8")
    return path


GOOD = "version: 1\nstatus: to_confirm\ngovernorates:\n  - {code: 1, fr: Tunis, ar: تونس, evidence: [LA GOULETTE]}\n"


def test_a_good_file_loads(tmp_path):
    assert governorates.load(_file(tmp_path, GOOD))[1].name_ar == "تونس"


@pytest.mark.parametrize("body", [
    "",
    "version: 2\nstatus: to_confirm\ngovernorates:\n  - {code: 1, fr: Tunis, ar: تونس, evidence: [X]}\n",
    "version: 1\nstatus: guessed\ngovernorates:\n  - {code: 1, fr: Tunis, ar: تونس, evidence: [X]}\n",
    "version: 1\nstatus: to_confirm\ngovernorates: []\n",
    GOOD + "  - {code: 1, fr: Ariana, ar: أريانة, evidence: [X]}\n",          # a code twice
    "version: 1\nstatus: to_confirm\ngovernorates:\n  - {code: 1, fr: Tunis, ar: Tunis, evidence: [X]}\n",  # not Arabic
    "version: 1\nstatus: to_confirm\ngovernorates:\n  - {code: 1, fr: Tunis, ar: تونس, evidence: []}\n",     # no evidence
    "version: 1\nstatus: to_confirm\ngovernorates:\n  - {code: 0, fr: Tunis, ar: تونس, evidence: [X]}\n",
    "version: 1\nstatus: to_confirm\ngovernorates:\n  - {code: 1, fr: '', ar: تونس, evidence: [X]}\n",
])
def test_a_bad_file_is_refused_whole(tmp_path, body):
    with pytest.raises(ConfigError):
        governorates.load(_file(tmp_path, body))
