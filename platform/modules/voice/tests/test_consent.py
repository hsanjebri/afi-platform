import threading

import pytest

from modules.audit import contract as audit
from modules.voice import contract as voice
from modules.voice.tests.fakes import (
    actions,
    clip,
    consent,
    delayed_audit,
    history,
    make_session,
    patch_detect,
    patch_inference,
    until,
)


@pytest.fixture(autouse=True)
def _speech(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


def _in_thread(fn):
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as error:
            box["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def test_no_audio_reaches_inference_before_consent(monkeypatch):
    log = patch_inference(monkeypatch)
    session, publisher = make_session(granted=False)
    assert voice.phase(session) == "awaiting"
    assert voice.handle_utterance(session, clip()).outcome == "consent_required"
    assert log.transcribe_requests == []
    assert publisher.of("reply")[0].notice == "consent_required"

    # while the grant is being written the gate is still closed
    gate = delayed_audit(monkeypatch)
    thread, box = _in_thread(lambda: voice.record_consent(session, consent()))
    assert gate.entered.wait(5)
    assert voice.phase(session) == "recording" and not voice.has_consent(session)
    assert voice.handle_utterance(session, clip()).outcome == "consent_required"
    assert log.transcribe_requests == []
    gate.set()
    thread.join(5)
    assert "error" not in box and voice.has_consent(session)
    assert voice.handle_utterance(session, clip()).outcome == "spoken"
    assert len(log.transcribe_requests) == 1


def test_failed_consent_record_ends_session(monkeypatch):
    log = patch_inference(monkeypatch)

    def failing(event, *args, **kwargs):
        raise RuntimeError("store down")

    session, _ = make_session(granted=False)
    monkeypatch.setattr(audit, "record", failing)
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent())
    assert voice.phase(session) == "ended" and session.end_reason == "consent_failed"
    assert voice.handle_utterance(session, clip()).outcome == "session_closed"
    assert log.transcribe_requests == []


def test_second_grant_on_a_session_is_refused():
    session, _ = make_session(session_id="s-two")
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent())
    assert actions("s-two") == ["voice.consent_granted"]
    assert voice.has_consent(session)  # the refusal did not disturb the open session


def test_second_consent_while_first_is_recording_is_refused(monkeypatch):
    session, _ = make_session(granted=False, session_id="s-rec")
    gate = delayed_audit(monkeypatch)
    thread, box = _in_thread(lambda: voice.record_consent(session, consent()))
    assert gate.entered.wait(5)
    until(lambda: voice.phase(session) == "recording")
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent())
    assert voice.phase(session) == "recording"  # the second attempt did not end or restart the first
    gate.set()
    thread.join(5)
    assert voice.has_consent(session)
    assert actions("s-rec") == ["voice.consent_granted"]


def test_consent_after_end_raises_session_ended_with_notice():
    session, _ = make_session(granted=False)
    voice.end_session(session, "participant_left")
    with pytest.raises(voice.SessionEnded) as error:
        voice.record_consent(session, consent())
    assert error.value.notice == "session_ended"
    assert voice.phase(session) == "ended"
    assert actions("s-1") == []

    session, _ = make_session(session_id="s-after-grant")
    voice.end_session(session, "revoked")
    with pytest.raises(voice.SessionEnded):
        voice.record_consent(session, consent())


def test_grant_completing_after_end_does_not_open(monkeypatch):
    session, _ = make_session(granted=False, session_id="s-late")
    gate = delayed_audit(monkeypatch)
    thread, box = _in_thread(lambda: voice.record_consent(session, consent()))
    assert gate.entered.wait(5)
    voice.end_session(session, "revoked")
    assert voice.phase(session) == "ended"
    gate.set()
    thread.join(5)
    assert isinstance(box.get("error"), voice.ConsentNotRecorded)
    assert voice.phase(session) == "ended" and not voice.has_consent(session)
    assert session.end_reason == "revoked"  # the completion did not rewrite the end reason


def test_ended_is_terminal_for_every_late_completion(monkeypatch):
    session, _ = make_session(session_id="s-term")
    voice.end_session(session, "participant_left")
    voice.end_session(session, "fatal")  # idempotent: the first reason stands
    assert session.end_reason == "participant_left"
    assert voice.record_revocation(session) is True
    assert voice.phase(session) == "ended" and not voice.has_consent(session)


def test_delayed_grant_then_immediate_revocation_history_order(monkeypatch):
    session, _ = make_session(granted=False, session_id="s-order")
    gate = delayed_audit(monkeypatch)
    consenting, consent_box = _in_thread(lambda: voice.record_consent(session, consent()))
    assert gate.entered.wait(5)

    closing, _ = _in_thread(lambda: voice.end_session(session, "revoked"))
    until(lambda: voice.phase(session) == "ended")  # the gate closes without waiting for either write
    assert not gate.is_set()
    closing.join(5)

    revoking, revoke_box = _in_thread(lambda: voice.record_revocation(session))
    assert not session.grant_resolved.is_set()
    assert actions("s-order") == []  # no revocation entry (and no grant) exists yet
    assert revoking.is_alive()

    gate.set()
    until(lambda: not revoking.is_alive() and not consenting.is_alive())
    assert revoke_box.get("value") is True
    assert actions("s-order") == ["voice.consent_granted", "voice.consent_revoked"]
    assert history("s-order")[1].details["reason"] == "revoked"
    assert voice.phase(session) == "ended"


def test_failed_grant_then_revocation_leaves_no_history(monkeypatch):
    session, _ = make_session(granted=False, session_id="s-fail")
    real = audit.record

    def failing(event, *args, **kwargs):
        if event.action == "voice.consent_granted":
            raise RuntimeError("store down")
        return real(event, *args, **kwargs)

    monkeypatch.setattr(audit, "record", failing)
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent())
    assert voice.revoke_consent(session) is False
    assert actions("s-fail") == []


def test_revocation_before_any_consent_leaves_no_history():
    session, _ = make_session(granted=False, session_id="s-none")
    assert voice.revoke_consent(session) is False
    assert voice.phase(session) == "ended" and actions("s-none") == []
    assert session.grant_resolved.is_set()  # nothing will ever be written, so nothing waits


def test_revocation_is_written_at_most_once():
    session, _ = make_session(session_id="s-once")
    assert voice.revoke_consent(session) is True
    assert voice.revoke_consent(session) is False
    assert actions("s-once") == ["voice.consent_granted", "voice.consent_revoked"]


def test_existing_entry_returned_keeps_gate_closed():
    audit.record(audit.AuditEvent(
        dedupe_key="voice.consent:s-dup:granted", at=consent().given_at, actor="someone", actor_kind="user",
        module="voice", action="voice.consent_granted", target="voice_session:s-dup",
        details={"nonce": "not-ours"}))
    session, _ = make_session(granted=False, session_id="s-dup")
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent())
    assert voice.phase(session) == "ended" and not voice.has_consent(session)
    assert voice.revoke_consent(session) is False  # the grant was not ours: no revocation either
    assert actions("s-dup") == ["voice.consent_granted"]


def test_wrong_notice_version_ends_session():
    session, _ = make_session(granted=False, session_id="s-ver")
    with pytest.raises(voice.ConsentNotRecorded):
        voice.record_consent(session, consent("v0"))
    assert voice.phase(session) == "ended" and session.end_reason == "consent_failed"
    assert actions("s-ver") == []


def test_consent_entry_holds_no_personal_data():
    session, _ = make_session(session_id="s-pd", level=None, actor="pseudo-7")
    voice.revoke_consent(session)
    granted, revoked = history("s-pd")
    assert set(granted.details) == {"nonce", "notice_version", "level"}
    assert granted.details["level"] == "unset" and granted.details["notice_version"] == "v1"
    assert set(revoked.details) == {"nonce", "reason"}
    assert granted.actor == "pseudo-7" and granted.actor_kind == "user"
    assert granted.target == "voice_session:s-pd"


def test_revocation_gives_up_when_the_grant_write_never_resolves(monkeypatch, caplog):
    session, _ = make_session(granted=False, session_id="s-hung", consent_timeout_s=0.3)
    gate = delayed_audit(monkeypatch)
    consenting, _box = _in_thread(lambda: voice.record_consent(session, consent()))
    try:
        assert gate.entered.wait(5)
        voice.end_session(session, "revoked")
        revoking, revoke_box = _in_thread(lambda: voice.record_revocation(session))
        revoking.join(5)  # bounded by the consent timeout, not by the hung write
        assert not revoking.is_alive() and revoke_box.get("value") is False
        assert actions("s-hung") == []
    finally:
        gate.set()
        consenting.join(5)
    assert actions("s-hung") == ["voice.consent_granted"]  # the revocation was given up, never written later
    assert voice.phase(session) == "ended"
    assert "s-hung" in caplog.text and "consent_granted" not in caplog.text
