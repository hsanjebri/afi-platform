"""Every user-facing text catalogue: the English of a key is not its French, and no English value carries French."""

import importlib
import pkgutil
import re

import pytest

from modules.proc_legal_assistant import notes as legal_notes

PACKAGES = ("modules.proc_assistant", "modules.proc_legal_assistant", "modules.agent", "modules.proc_conversation")
FRENCH_ACCENTS = re.compile("[àâçéèêëîïôûùüÿœ]", re.IGNORECASE)
FRENCH_STOP_WORDS = frozenset("le la les des du est sont pour avec une aux sur".split())

# (catalogue name, key path) whose English is legitimately the French: a bare unit, or no word at all
SAME_AS_FRENCH: frozenset[tuple[str, str]] = frozenset({
    ("labels.STEP", "signature_date"), ("labels.MILESTONE", "j60"), ("labels.MILESTONE", "j90"),
    ("labels.MILESTONE", "j120"), ("labels.SOLVER_STATUS", "OPTIMAL"),
    ("texts.TEXTS", "citation"), ("texts.TEXTS", "citation_no_version"), ("texts.TEXTS", "nature_services"),
    ("facts.TEXTS", "citation"), ("facts.TEXTS", "citation_no_version"), ("facts.TEXTS", "nature_services"),
})


def _has_pair(obj) -> bool:
    if isinstance(obj, dict):
        return (isinstance(obj.get("fr"), str) and isinstance(obj.get("en"), str)) or any(
            _has_pair(v) for v in obj.values())
    return False


def _flatten(obj, path=""):
    if isinstance(obj, dict) and isinstance(obj.get("fr"), str):
        yield path, obj["fr"], obj.get("en")
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from _flatten(value, f"{path}.{key}" if path else str(key))


def catalogues() -> dict[str, dict]:
    """Every module-level dict that holds `{fr, en}` pairs, found by walking the packages (private ones too)."""
    found: dict[str, dict] = {}
    for package in PACKAGES:
        root = importlib.import_module(package)
        for info in pkgutil.walk_packages(root.__path__, package + "."):
            if ".tests" in info.name:
                continue
            module = importlib.import_module(info.name)
            for name, value in vars(module).items():
                if isinstance(value, dict) and _has_pair(value) and getattr(value, "__module__", None) is None:
                    found[f"{info.name}.{name}"] = value
    for note in legal_notes.NOTES:
        found[f"{legal_notes.__name__}.NOTES.{note.id}"] = note.text
    return found


def short(name: str) -> str:
    return ".".join(name.split(".")[-2:])


def entries():
    return [pytest.param(short(name), path, fr, en, id=f"{short(name)}[{path}]")
            for name, table in catalogues().items() for path, fr, en in _flatten(table)]


def test_the_known_catalogues_are_enumerated():
    names = set(catalogues())
    for expected in ("briefing.TEXTS", "briefing.TOPIC_QUESTIONS", "briefing.DRAFT_FAILED", "briefing.REMINDER_HELP",
                     "briefing.OUT_OF_SCOPE", "briefing._LINE_LABELS", "code_answer.TEXTS", "memory.NUMBER_UNCLEAR",
                     "labels.STATUS", "labels.ALTERNATIVE", "texts.TEXTS", "notes.NONE_TEXT", "prompts.DEFAULT_TEXTS"):
        assert any(short(n) == expected or n.endswith("." + expected) for n in names), expected
    assert len(entries()) > 100
    assert not {k for k in SAME_AS_FRENCH} - {(e.values[0], e.values[1]) for e in entries()}  # no stale allowance


@pytest.mark.parametrize(("name", "path", "fr", "en"), entries())
def test_the_english_of_a_key_is_not_its_french(name, path, fr, en):
    assert isinstance(en, str) and en.strip(), (name, path)
    if (name, path) not in SAME_AS_FRENCH:
        assert en != fr, f"{name}[{path}] has its French as English"


@pytest.mark.parametrize(("name", "path", "fr", "en"), entries())
def test_an_english_value_has_no_french_accent_or_stop_word(name, path, fr, en):
    words = set(re.findall(r"[^\W\d_]+", re.sub(r"\{[^}]*\}", " ", en).casefold()))
    assert not FRENCH_ACCENTS.search(re.sub(r"\{[^}]*\}", " ", en)), f"{name}[{path}]: {en!r}"
    assert not (words & FRENCH_STOP_WORDS), f"{name}[{path}]: {sorted(words & FRENCH_STOP_WORDS)}"


def test_the_checks_bite():
    assert FRENCH_ACCENTS.search("Voici la réponse") and not FRENCH_ACCENTS.search("Here is the answer")
    assert {"le", "pour"} <= set(re.findall(r"[^\W\d_]+", "pour le dossier"))
