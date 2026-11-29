"""Morning briefing delivery (#88): audio goes as a document with the text as caption, else as a message."""
from modules.proc_contracts import deliver
from modules.proc_contracts.contract import send_briefing
from modules.proc_contracts.notify import NotificationFailed


class FakeSender:
    channel = "fake"

    def __init__(self, roles=("director_general",), fail: dict[str, int] | None = None):
        self._roles = frozenset(roles)
        self.fail = dict(fail or {})
        self.documents: list[tuple[str, str, bytes, str, str]] = []

    def roles(self) -> frozenset[str]:
        return self._roles

    def send_document(self, role: str, filename: str, data: bytes, mime_type: str, caption: str) -> None:
        if self.fail.get(role, 0) > 0:
            self.fail[role] -= 1
            raise NotificationFailed("HTTP 502")
        self.documents.append((role, filename, data, mime_type, caption))


class FakeNotifier:
    channel = "fake"

    def __init__(self, roles=("director_general",)):
        self._roles = frozenset(roles)
        self.sent: list[tuple[str, str]] = []

    def roles(self) -> frozenset[str]:
        return self._roles

    def send(self, role: str, text: str) -> None:
        self.sent.append((role, text))


def test_send_briefing_audio_uses_document():
    sender = FakeSender()
    delivery = send_briefing("Point du matin.", audio=b"RIFF", sender=sender)
    assert delivery.configured and delivery.kind == "audio" and delivery.sent == ["director_general"]
    assert sender.documents == [("director_general", "briefing.wav", b"RIFF", "audio/wav", "Point du matin.")]


def test_send_briefing_without_audio_uses_message():
    notifier = FakeNotifier()
    delivery = send_briefing("Point du matin.", notifier=notifier)
    assert delivery.kind == "text" and delivery.sent == ["director_general"]
    assert notifier.sent == [("director_general", "Point du matin.")]


def test_send_briefing_unconfigured_reports_configured_false(monkeypatch):
    monkeypatch.setattr(deliver, "_defaults", lambda: None)
    delivery = send_briefing("Point du matin.")
    assert delivery.configured is False and delivery.kind == "none" and delivery.sent == []


def test_missing_role_chat_is_reported_failed_not_raised():
    sender = FakeSender(roles=("procurement_officer",))
    delivery = send_briefing("Point du matin.", audio=b"RIFF", sender=sender)
    assert delivery.sent == [] and delivery.failed == {"director_general": "no_chat_for_role"}


def test_audio_failure_reports_the_safe_reason():
    sender = FakeSender(fail={"director_general": 3})
    delivery = deliver.send_briefing("Point du matin.", audio=b"RIFF", sender=sender, sleep=lambda _s: None)
    assert delivery.failed == {"director_general": "HTTP 502"} and delivery.sent == []
