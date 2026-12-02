"""An optional summariser (a local model) only ever sees text with names, phones, CIN and RNE removed, and its
wording lands in the observations field, never in a date or a statement."""
from modules.proc_minutes.tests.minutes_helpers import SAMPLE, draft

PII = ("\n00:05:00.000 --> 00:05:09.000\n"
       "Avis défavorable de M. Karim Ben Salah, joignable au 98 123 456, CIN 07654321, RNE 1234567A, "
       "karim.fictif@example.test.\n")


def test_summariser_gets_no_personal_data(world):
    seen: list[str] = []

    def summarise(text: str) -> str:
        seen.append(text)
        return "Résumé de test."

    d = draft(transcript=SAMPLE + PII, summarise=summarise)
    [text] = seen
    for secret in ("98 123 456", "07654321", "1234567A", "karim.fictif@example.test"):
        assert secret not in text
    assert "Avis défavorable" in text                       # the words stay, the personal data goes
    assert d.fields["observations"] == "Résumé de test."


def test_summariser_output_never_changes_dates_or_statements(world):
    plain = draft()
    worded = draft(summarise=lambda text: "Le rapport a été remis le 1er janvier 2020.")
    assert worded.fields["proposed_steps"] == plain.fields["proposed_steps"]
    assert worded.fields["statements"] == plain.fields["statements"]


def test_without_a_summariser_nothing_is_sent_anywhere_and_observations_stay_empty(world):
    assert draft().fields["observations"] == ""
