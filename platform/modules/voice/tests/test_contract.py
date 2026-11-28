import re
import subprocess
import sys
from pathlib import Path

import pytest

from modules.voice import contract, notices
from modules.voice.tests import fakes

DIGITS = re.compile(r"[0-9٠-٩۰-۹]")
PLATFORM = Path(__file__).resolve().parents[3]


def test_health_reports_ok_and_no_schema():
    h = contract.health()
    assert h.module == "voice" and h.status == "ok" and h.db_schema is None
    assert contract.SCHEMA is None and contract.PLANNED == []


def test_contract_exports_functions():
    for name in contract.FUNCTIONS:
        assert callable(getattr(contract, name)), name
    for name in contract.__all__:
        assert hasattr(contract, name), name
    assert contract.SPEECH_RATES == frozenset({8000, 16000})


def test_contract_import_does_not_import_livekit():
    code = "import sys; import modules.voice.contract, modules.voice.service; " \
           "assert not any(m == 'livekit' or m.startswith('livekit.') for m in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], cwd=PLATFORM, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-500:]


def test_voice_owns_no_table():
    assert contract.SCHEMA is None
    migration = (PLATFORM / "modules" / "voice" / "migrations" / "voice_0001_schema.py").read_text()
    assert "create_table" not in migration
    assert not list((PLATFORM / "modules" / "voice" / "migrations").glob("voice_0002*"))


def test_notices_contain_no_digits():
    codes = set(contract.NoticeCode.__args__)
    assert set(notices.NOTICES) == codes
    for code, entry in notices.NOTICES.items():
        assert set(entry) == {"fr", "ar"}, code
        for language, text in entry.items():
            assert text.strip() and not DIGITS.search(text), (code, language)
    assert notices.NOTICES["session_ended"]["fr"] == (
        "Cette session vocale est terminée ; ouvrez une nouvelle session pour parler à nouveau.")


def test_notice_language_and_text():
    assert notices.notice_language("aeb", None) == "ar"
    assert notices.notice_language("fr", "ar-TN") == "fr"
    assert notices.notice_language(None, "ar-TN") == "ar"
    assert notices.notice_language(None, "fr-FR") == "fr"
    assert contract.notice_text("nothing_heard", "ar") == notices.NOTICES["nothing_heard"]["ar"]
    assert contract.notice_text("nothing_heard", "de") == notices.NOTICES["nothing_heard"]["fr"]


def test_placeholder_responder_has_no_digit_and_is_public():
    for language in ("fr", "ar", "aeb", None):
        reply = contract.placeholder_responder(contract.ResponderInput(text="x", language=language, session_id="s"))
        assert reply.level == "public" and reply.text.strip() and not DIGITS.search(reply.text)


def test_models_hide_audio_and_text_in_repr_and_errors():
    pcm = b"\x01\x02" * 8
    assert "\\x01" not in repr(contract.AudioClip(pcm=pcm))
    for obj in (contract.Transcript(text="secret words"), contract.ResponderReply(text="secret words"),
                contract.ReplyMessage(session_id="s", text="secret words", notice_text="secret words"),
                contract.TranscriptMessage(session_id="s", text="secret words")):
        assert "secret words" not in repr(obj)
    with pytest.raises(Exception) as error:
        contract.AudioClip(pcm=pcm, sample_rate=12345)
    assert "x01" not in str(error.value)


def test_session_ended_carries_notice_and_clip_duration():
    assert contract.SessionEnded.notice == "session_ended"
    assert contract.AudioClip(pcm=bytes(32000), sample_rate=16000).duration_ms == 1000
    assert fakes.clip(100).duration_ms == 100
