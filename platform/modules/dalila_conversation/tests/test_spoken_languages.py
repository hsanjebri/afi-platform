"""The spoken reply follows the language of the reply; a language with no voice stays written, never read in French."""
import pytest

from modules.dalila_conversation import spoken
from modules.dalila_conversation.contract import RESTART_KEY, ConverseReply, SpokenRequest
from modules.dalila_conversation.tests.conversation_helpers import labels
from modules.dalila_conversation.tests.test_spoken import CID, DEVICE, Flow, choice, reply
from modules.voice import contract as voice


@pytest.fixture
def voices(monkeypatch):
    """Only French, Arabic and English have a voice, as in `voices.yaml`: the others return None."""
    calls = []

    def synthesize(text, language, *, level=None, settings=None, product=None):
        calls.append(language)
        if language not in ("fr", "ar", "en"):
            return None
        return voice.Synthesis(audio=b"RIFF", mime_type="audio/wav", voice_locale=language)

    monkeypatch.setattr(voice, "synthesize", synthesize)
    return calls


def say(flow: Flow, transcript: str = "Sfax", language: str | None = None):
    return spoken.converse_spoken(
        SpokenRequest(device_id=DEVICE, conversation_id=CID, transcript=transcript, language=language),
        converse=flow.converse, resume=flow.resume)


def test_the_reply_is_synthesised_in_its_own_language(voices):
    out = say(Flow(after=reply(step="zone", text="Which industrial zone?", choices=[], language="en")))
    assert voices == ["en"] and out.spoken is True and out.audio_b64


@pytest.mark.parametrize(("language", "text"), [("de", "In welcher Industriezone?"),
                                                ("tr", "Hangi sanayi bölgesinde?")])
def test_a_language_without_voice_stays_written(voices, language, text):
    out = say(Flow(after=reply(step="zone", text=text, choices=[], language=language)))
    assert voices == [language]            # asked for its own language, never for French
    assert (out.audio_b64, out.audio_mime, out.spoken) == (None, None, False)
    assert out.reply.text == text


def test_the_old_script_guess_is_gone():
    assert not hasattr(spoken, "reply_language")


def test_a_latin_arabic_reply_is_not_guessed_from_its_script(voices):
    # an Arabic-script text in a reply that says `fr` is spoken as `fr`: the reply's language decides
    say(Flow(after=reply(step="zone", text="أي منطقة؟", choices=[], language="fr")))
    assert voices == ["fr"]


FIVE = [choice("governorate:34", "Sfax", "صفاقس", 34), choice("governorate:51", "Sousse", "سوسة", 51),
        choice(RESTART_KEY, "Recommencer", "من جديد", None)]


@pytest.mark.parametrize("transcript", ["Sfax", "I want land in Sfax", "ich suche in Sfax", "Sfax'ta arıyorum"])
def test_matching_stays_correct_with_five_labels(transcript):
    assert spoken.match_choice(transcript, FIVE) == "governorate:34"


def test_a_shared_label_gives_none_not_a_wrong_button():
    # two buttons carrying the same label in every language tie: the words go in as typed text
    twins = [choice("governorate:1", "Tunis", "تونس", 1), choice("governorate:2", "Tunis", "تونس", 2)]
    assert spoken.match_choice("Tunis", twins) is None


def test_a_translated_label_matches_its_button():
    from modules.dalila_conversation.contract import ChoiceOption
    all_zones = ChoiceOption(key="zone:any", labels=labels("Toutes les zones", "كل المناطق", "All zones",
                                                           "Alle Zonen", "Tüm bölgeler"), value=None)
    zone = choice("zone:1", "Zone du port", "منطقة الميناء", 1)
    for said in ("all zones", "alle zonen", "tüm bölgeler"):
        assert spoken.match_choice(said, [all_zones, zone]) == "zone:any"
