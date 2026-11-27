import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.language import contract
from modules.language.contract import (
    ALLOWED_SCRIPTS,
    Detection,
    DetectionReport,
    Rewrite,
    VarietyScore,
    variety_code,
)

EIGHT = {"fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"}


def _detection(**kw):
    base = dict(language="fr", script="Latn", confidence=0.9, low_confidence=False, decided_by="code",
                model_status="not_needed", mixed=False)
    base.update(kw)
    return Detection(**base)


def test_health_is_ok_and_lists_functions():
    h = contract.health()
    assert h.module == "language" and h.status == "ok" and h.db_schema is None
    assert h.details["functions"] == contract.FUNCTIONS
    assert h.details["model_tasks"] == ["language.detect", "language.rewrite_reply", "language.arabizi_refine"]


def test_every_listed_function_is_callable():
    for fn in contract.FUNCTIONS:
        assert callable(getattr(contract, fn))


def test_language_codes_are_the_eight():
    assert set(contract.LanguageCode.__args__) == EIGHT
    assert set(ALLOWED_SCRIPTS) == EIGHT


def test_allowed_scripts():
    assert ALLOWED_SCRIPTS["aeb"] == ("Arab", "Latn")
    assert ALLOWED_SCRIPTS["fr"] == ("Latn",)
    for code in ("arq", "ayl"):
        assert ALLOWED_SCRIPTS[code] == ("Arab",)
        with pytest.raises(ValueError):
            variety_code(code, "Latn")
    with pytest.raises(ValueError):
        variety_code("fr", "Arab")


def test_variety_code():
    assert variety_code("aeb", "Latn") == "aeb-Latn"
    assert variety_code("aeb", "Arab") == "aeb"
    assert variety_code("ar", "Arab") == "ar"
    assert variety_code("tr", "Latn") == "tr"


def test_detection_rejects_script_not_allowed():
    with pytest.raises(ValidationError):
        _detection(language="arq", script="Latn")
    with pytest.raises(ValidationError):
        _detection(language="fr", script="Arab")
    assert _detection(language="aeb", script="Latn").script == "Latn"


def test_detection_none_language_requires_none_script():
    assert _detection(language=None, script=None, decided_by="none").language is None
    with pytest.raises(ValidationError):
        _detection(language=None, script="Latn")
    with pytest.raises(ValidationError):
        _detection(language="fr", script=None)


def test_rewrite_rejects_invalid_pair():
    with pytest.raises(ValidationError):
        Rewrite(text="x", rewritten=False, language="fr", script="Arab", reason="same_language")
    ok = Rewrite(text="x", rewritten=False, language="aeb", script="Latn", reason="same_language")
    assert ok.text == "x"


def test_report_kind_is_self_test():
    score = VarietyScore(n=0, correct=0, accuracy=0.0, confident_errors=0)
    report = DetectionReport(path="code", per_variety={}, per_kind={}, overall=score)
    assert report.kind == "self_test"


def test_no_internal_inference_import():
    root = Path(contract.__file__).parent
    pattern = re.compile(r"^\s*(?:from|import)\s+(modules\.inference[\w.]*)(?:\s+import\s+(\w+))?", re.M)
    for path in root.rglob("*.py"):
        for module, name in pattern.findall(path.read_text(encoding="utf-8")):
            ok = module == "modules.inference.contract" or (module == "modules.inference" and name == "contract")
            assert ok, f"{path.name} imports {module}"
