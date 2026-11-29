"""The Langfuse text gate and its settings (#20): thresholds at their boundaries, stricter-not-cleverer."""
import pytest
from pydantic import ValidationError

from kernel.config import Settings, TraceSettings
from modules.inference.trace_gate import decide_text

OK = dict(level="internal", local=False, known_values=[], persons=[], texts=["Quelle est la règle du délai ?"])


def decide(**kw):
    return decide_text(**{**OK, **kw})


def test_plain_internal_text_is_exported():
    assert decide() == "exported"


def test_public_is_exported_confidential_and_personal_are_not():
    assert decide(level="public") == "exported"
    assert decide(level="confidential") == "level_too_high"
    assert decide(level="personal") == "level_too_high"
    assert decide(level="unknown-level") == "level_too_high"


def test_local_destination_exports_no_text():
    assert decide(local=True) == "local_unredacted"


def test_empty_text_list_is_fine():
    assert decide(texts=[]) == "exported"


def test_known_person_inside_a_longer_word_exports_no_text():
    # a name glued into a longer token is not matched by a word scan: any known person refuses
    assert decide(persons=["Testperson"], texts=["Contact Testperson2"]) == "known_values_present"


def test_one_known_value_is_enough_to_refuse():
    assert decide(known_values=["REF-0001"]) == "known_values_present"
    assert decide(persons=["Sentinelle"]) == "known_values_present"


def test_blank_known_values_do_not_refuse():
    assert decide(known_values=[""], persons=[""]) == "exported"


def test_email_split_over_two_strings_exports_no_text():
    assert decide(texts=["écrire à jean.dupont", "@example.org merci"]) == "output_withheld"
    assert decide(texts=["jean.dupont@", "example.org"]) == "output_withheld"


def test_email_in_one_string_exports_no_text():
    assert decide(texts=["jean.dupont@example.org"]) == "output_withheld"


def test_status_priority_level_then_local_then_known_then_scan():
    assert decide(level="confidential", local=True, persons=["x"]) == "level_too_high"
    assert decide(local=True, persons=["x"]) == "local_unredacted"
    assert decide(persons=["x"], texts=["jean@example.org"]) == "known_values_present"


@pytest.fixture
def env(monkeypatch):
    import os
    for name in [k for k in os.environ if k.startswith("LANGFUSE_")]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(TraceSettings.model_config, "env_file", None)
    return monkeypatch


def test_disabled_by_default(env):
    s = TraceSettings(_env_file=None)
    assert s.enabled is False and s.host is None and Settings(_env_file=None).trace.enabled is False


@pytest.mark.parametrize("field,low,high", [("lookback_hours", 1, 168), ("batch_size", 1, 1000),
                                            ("payload_ttl_hours", 1, 168)])
def test_bounds(env, field, low, high):
    assert getattr(TraceSettings(_env_file=None, **{field: low}), field) == low
    assert getattr(TraceSettings(_env_file=None, **{field: high}), field) == high
    for bad in (low - 1, high + 1):
        with pytest.raises(ValidationError):
            TraceSettings(_env_file=None, **{field: bad})


def test_enabled_needs_host_and_both_keys(env):
    with pytest.raises(ValidationError):
        TraceSettings(_env_file=None, enabled=True, host="http://langfuse-web:3000")
    s = TraceSettings(_env_file=None, enabled=True, host="http://langfuse-web:3000/", public_key="pk-x",
                      secret_key="sk-x")
    assert s.host == "http://langfuse-web:3000"


def test_keys_are_secret_everywhere(env):
    s = TraceSettings(_env_file=None, host="http://h:3000", public_key="pk-sentinel-1", secret_key="sk-sentinel-2")
    for text in (repr(s), str(s), repr(s.model_dump()), s.model_dump_json()):
        assert "sentinel" not in text
    with pytest.raises(ValidationError) as err:
        TraceSettings(_env_file=None, host="http://u:p@h:3000", secret_key="sk-sentinel-2")
    assert "sentinel" not in str(err.value)
