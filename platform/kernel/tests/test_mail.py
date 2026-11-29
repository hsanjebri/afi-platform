import logging
import smtplib

import pytest

from kernel import mail
from kernel.mail import MailFailed, MailSettings, RecordingMailer, SmtpMailer, default_mailer

SECRET = "pw-Zx9-not-real"
BODY = "corps-unique-du-message"


class FakeSMTP:
    calls: list = []
    instances: list = []
    raise_on_send: Exception | None = None

    def __init__(self, host, port, timeout=None, context=None):
        self.kind = type(self).__name__
        FakeSMTP.instances.append(self)
        FakeSMTP.calls.append((self.kind, host, port, timeout, context is not None))
        self.messages = []

    def starttls(self, context=None):
        FakeSMTP.calls.append(("starttls", context is not None))

    def login(self, user, password):
        FakeSMTP.calls.append(("login", user, password))

    def send_message(self, msg):
        if FakeSMTP.raise_on_send:
            raise FakeSMTP.raise_on_send
        FakeSMTP.calls.append(("send",))
        self.messages.append(msg)

    def quit(self):
        FakeSMTP.calls.append(("quit",))


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture
def fake(monkeypatch):
    FakeSMTP.calls, FakeSMTP.instances, FakeSMTP.raise_on_send = [], [], None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)
    return FakeSMTP


@pytest.fixture
def env(monkeypatch):
    for n in mail.ENV_NAMES:
        monkeypatch.delenv(n, raising=False)
    mail.get_mail_settings.cache_clear()
    yield monkeypatch
    mail.get_mail_settings.cache_clear()


def settings(**kw) -> MailSettings:
    base = dict(user="", password="", host="smtp.example.test", port=587, from_address="no-reply@example.test", tls="starttls")
    base.update(kw)
    return MailSettings(_env_file=None, **{("SMTP_FROM" if k == "from_address" else k): v for k, v in base.items()})


def test_not_configured_without_host_or_sender(env):
    assert default_mailer() is None
    env.setenv("SMTP_HOST", "smtp.example.test")
    mail.get_mail_settings.cache_clear()
    assert default_mailer() is None
    env.setenv("SMTP_FROM", "no-reply@example.test")
    mail.get_mail_settings.cache_clear()
    assert isinstance(default_mailer(), SmtpMailer)
    env.setenv("SMTP_HOST", "")
    mail.get_mail_settings.cache_clear()
    assert default_mailer() is None


def test_starttls_default(fake):
    s = settings(user="u@example.test", password=SECRET)
    SmtpMailer(s).send("to@example.test", "Sujet é", "Bonjour — شكرا")
    kinds = [c[0] for c in fake.calls]
    assert kinds == ["FakeSMTP", "starttls", "login", "send", "quit"]
    assert fake.calls[0][1:] == ("smtp.example.test", 587, 10.0, False)
    assert fake.calls[2] == ("login", "u@example.test", SECRET)
    msg = fake.instances[0].messages[0]
    assert (msg["From"], msg["To"], msg["Subject"]) == ("no-reply@example.test", "to@example.test", "Sujet é")
    assert msg.get_content_charset() == "utf-8"
    assert "شكرا" in msg.get_content()


def test_ssl_mode(fake):
    SmtpMailer(settings(tls="ssl", port=465, user="u", password=SECRET)).send("to@example.test", "s", "b")
    kinds = [c[0] for c in fake.calls]
    assert kinds == ["FakeSMTPSSL", "login", "send", "quit"]
    assert fake.calls[0][1:] == ("smtp.example.test", 465, 10.0, True)


def test_no_login_without_user(fake):
    SmtpMailer(settings()).send("to@example.test", "s", "b")
    assert [c[0] for c in fake.calls] == ["FakeSMTP", "starttls", "send", "quit"]


def test_no_credentials_without_tls(env, fake):
    env.setenv("SMTP_HOST", "smtp.example.test")
    env.setenv("SMTP_FROM", "no-reply@example.test")
    env.setenv("SMTP_TLS", "none")
    env.setenv("SMTP_USER", "u")
    env.setenv("SMTP_PASSWORD", SECRET)
    assert default_mailer() is None
    assert fake.calls == []
    # without a user, plain mode sends with neither starttls nor login
    SmtpMailer(settings(tls="none")).send("to@example.test", "s", "b")
    assert [c[0] for c in fake.calls] == ["FakeSMTP", "send", "quit"]


def test_failure_message_is_class_only(fake):
    fake.raise_on_send = smtplib.SMTPRecipientsRefused({"victim@example.test": (550, b"no victim@example.test")})
    with pytest.raises(MailFailed) as ei:
        SmtpMailer(settings()).send("victim@example.test", "s", "b")
    assert str(ei.value) == "SMTPRecipientsRefused"
    assert "victim" not in repr(ei.value)
    assert fake.calls[-1] == ("quit",)


@pytest.mark.parametrize("to", ["a@example.test\r\nBcc: x@example.test", "a@example.test\nBcc: x@example.test"])
def test_header_injection_refused(fake, to):
    with pytest.raises(MailFailed):
        SmtpMailer(settings()).send(to, "s", "b")
    assert not any(c[0] == "send" for c in fake.calls)


def test_malformed_settings_mean_not_configured(env, caplog):
    env.setenv("SMTP_PORT", "not-a-number-xyz")
    for host in ("smtp.example.test", ""):
        env.setenv("SMTP_HOST", host)
        mail.get_mail_settings.cache_clear()
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            assert default_mailer() is None
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        text = warnings[0].getMessage()
        assert "port" in text and "not-a-number-xyz" not in text


def test_secrets_never_logged(env, fake, caplog):
    env.setenv("SMTP_HOST", "smtp.example.test")
    env.setenv("SMTP_FROM", "no-reply@example.test")
    env.setenv("SMTP_USER", "u")
    env.setenv("SMTP_PASSWORD", SECRET)
    env.setenv("SMTP_TIMEOUT_SECONDS", "0")  # invalid, next to the password
    with caplog.at_level(logging.DEBUG):
        assert default_mailer() is None
        mail.get_mail_settings.cache_clear()
        env.setenv("SMTP_TIMEOUT_SECONDS", "10")
        m = default_mailer()
        assert m is not None
        m.send("to@example.test", "s", BODY)
        fake.raise_on_send = smtplib.SMTPException(SECRET + BODY)
        with pytest.raises(MailFailed):
            m.send("to@example.test", "s", BODY)
    assert SECRET not in caplog.text and BODY not in caplog.text
    assert SECRET not in repr(mail.get_mail_settings())


def test_recording_mailer():
    r = RecordingMailer()
    r.send("a@example.test", "s", "b")
    assert r.sent == [("a@example.test", "s", "b")]
    with pytest.raises(MailFailed, match="RecordingMailer"):
        RecordingMailer(fail=True).send("a", "s", "b")
