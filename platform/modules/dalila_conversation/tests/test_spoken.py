"""The spoken turn (#34): words to a button or typed text, the normal turn, the reply spoken in Dalila's voice."""
import base64

import pytest
from pydantic import ValidationError

from modules.dalila_conversation import spoken
from modules.dalila_conversation.contract import (
    RESTART_KEY, ChoiceOption, ConverseReply, SpokenRequest,
)
from modules.dalila_conversation.tests.conversation_helpers import labels
from modules.voice import contract as voice

DEVICE = "device-abcdefghijklmnop"
CID = "0123456789abcdef0123456789abcdef"


def choice(key, fr, ar, value=1):
    return ChoiceOption(key=key, labels=labels(fr, ar), value=value)


GOVERNORATES = [choice("governorate:34", "Sfax", "صفاقس", 34), choice("governorate:51", "Sousse", "سوسة", 51),
                choice("governorate:61", "Sidi Bouzid", "سيدي بوزيد", 61), choice(RESTART_KEY, "Recommencer", "من جديد", None)]


def reply(step="governorate", text="Dans quel gouvernorat ?", choices=GOVERNORATES, outcome="question",
          language=None):
    language = language or ("ar" if spoken.reply_language(text) == "ar" else "fr")
    return ConverseReply(conversation_id=CID, step=step, text=text, language=language, choices=list(choices),
                         outcome=outcome, model_written=False)


class Flow:
    """Stands in for the contract's converse and resume, recording what the spoken turn sends."""

    def __init__(self, current=None, after=None):
        self.current = current or reply()
        self.after = after or reply(step="zone", text="Quelle zone ?", choices=[])
        self.sent = []
        self.resumed = []

    def converse(self, request):
        self.sent.append(request)
        return self.current if request.choice == RESTART_KEY else self.after

    def resume(self, request):
        self.resumed.append(request)
        return self.current


@pytest.fixture
def speech(monkeypatch):
    calls = []

    def synthesize(text, language, *, level=None, settings=None, product=None):
        calls.append({"text": text, "language": language, "level": level, "product": product})
        return voice.Synthesis(audio=b"RIFF-spoken", mime_type="audio/wav", voice_locale="ar-TN")

    monkeypatch.setattr(voice, "synthesize", synthesize)
    return calls


def turn(flow, transcript, conversation_id=CID, language="ar"):
    return spoken.converse_spoken(
        SpokenRequest(device_id=DEVICE, conversation_id=conversation_id, transcript=transcript, language=language),
        converse=flow.converse, resume=flow.resume)


# ---- matching words to a button ----

@pytest.mark.parametrize("said,key", [
    ("نحب أرض في صفاقس", "governorate:34"),
    ("بصفاقس", "governorate:34"),             # proclitic
    ("sfax s'il vous plaît", "governorate:34"),
    ("Je cherche à SOUSSE", "governorate:51"),
    ("في سوسه", "governorate:51"),            # taa marbuta written as haa
    ("سيدي بوزيد", "governorate:61"),
])
def test_one_button_is_matched(said, key):
    assert spoken.match_choice(said, GOVERNORATES) == key


@pytest.mark.parametrize("said", ["", "   ", "نحب أرض", "Sfax ou Sousse", "عاود من جديد", "sfaxien", "Recommencer"])
def test_none_or_several_or_restart_give_no_button(said):
    assert spoken.match_choice(said, GOVERNORATES) is None


def test_normalise_folds_arabic_and_accents():
    assert spoken.normalise("إِلَى «القيروان»، Mètres!") == "الي القيروان metres"


@pytest.mark.parametrize("text,language", [("Dans quel gouvernorat ?", "fr"), ("في أي ولاية؟", "ar"),
                                           ("Lot 12 : ٣ lots", "ar")])
def test_reply_language_from_its_script(text, language):
    assert spoken.reply_language(text) == language


# ---- the turn ----

def test_matched_words_send_the_button_and_the_reply_is_spoken(speech):
    flow = Flow()
    out = turn(flow, "نحب أرض في صفاقس")
    assert [r.choice for r in flow.sent] == ["governorate:34"] and flow.sent[0].text is None
    assert flow.sent[0].conversation_id == CID and flow.resumed[0].conversation_id == CID
    assert out.matched_choice == "governorate:34" and out.reply.step == "zone"
    assert out.spoken and base64.b64decode(out.audio_b64) == b"RIFF-spoken" and out.audio_mime == "audio/wav"
    assert speech == [{"text": "Quelle zone ?", "language": "fr", "level": "public", "product": "dalila"}]


def test_unmatched_words_go_in_as_typed_text(speech):
    flow = Flow(current=reply(step="area", text="Quelle surface ?", choices=[]))
    out = turn(flow, "2000 متر مربع")
    assert flow.sent[0].choice is None and flow.sent[0].text == "2000 متر مربع"
    assert out.matched_choice is None


def test_no_conversation_starts_one_then_uses_the_words(speech):
    flow = Flow()
    out = turn(flow, "صفاقس", conversation_id=None)
    assert [r.choice for r in flow.sent] == [RESTART_KEY, "governorate:34"]
    assert flow.sent[1].conversation_id == CID and flow.resumed == []
    assert out.matched_choice == "governorate:34"


def test_arabic_reply_is_spoken_as_arabic(speech):
    turn(Flow(after=reply(step="zone", text="أي منطقة؟", choices=[])), "صفاقس")
    assert speech[0]["language"] == "ar" and speech[0]["product"] == "dalila"


def test_failed_synthesis_keeps_the_text_reply(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("engine down")

    monkeypatch.setattr(voice, "synthesize", broken)
    out = turn(Flow(), "صفاقس")
    assert out.reply.text == "Quelle zone ?" and not out.spoken and out.audio_b64 is None


def test_no_voice_keeps_the_text_reply(monkeypatch):
    monkeypatch.setattr(voice, "synthesize", lambda *a, **k: None)
    assert turn(Flow(), "صفاقس").spoken is False


def test_reply_longer_than_the_voice_limit_is_not_spoken(speech, monkeypatch):
    long = reply(step="zone", text="x" * (voice.get_voice_settings().max_reply_chars + 1), choices=[])
    out = turn(Flow(after=long), "صفاقس")
    assert speech == [] and out.spoken is False


@pytest.mark.parametrize("field,value", [("device_id", "short"), ("conversation_id", "nope"),
                                         ("transcript", ""), ("transcript", "x" * 501), ("language", "ja")])
def test_request_bounds(field, value):
    good = {"device_id": DEVICE, "conversation_id": CID, "transcript": "صفاقس", "language": "ar"}
    with pytest.raises(ValidationError):
        SpokenRequest(**{**good, field: value})


ZONES = [choice("zone:12", "Sidi Salem", "Sidi Salem", 12), choice("zone:13", "El Bustan", "El Bustan", 13),
         choice("zone:any", "Toutes les zones", "كل المناطق", None)]
LOTS = [choice("lot:12", "Lot 12", "القسط 12", 12), choice("lot:13", "Lot 13", "القسط 13", 13)]


@pytest.mark.parametrize("said,key", [
    ("بونجور, je cherche un terrain à Sidi Salehem.", "zone:12"),  # heard live on 29 Nov 2026
    ("à el boustane", "zone:13"),
    ("toutes les zones", "zone:any"),
    ("كل المناطق", "zone:any"),
])
def test_near_misses_of_recognition_still_match(said, key):
    assert spoken.match_choice(said, ZONES) == key


@pytest.mark.parametrize("said,key", [("le lot 12", "lot:12"), ("القسط 13", "lot:13"), ("lot 14", None),
                                      ("le lot douze", None)])
def test_digits_of_a_label_must_be_said_exactly(said, key):
    assert spoken.match_choice(said, LOTS) == key


def test_two_close_buttons_give_no_match():
    close = [choice("zone:1", "Sidi Salem", "Sidi Salem", 1), choice("zone:2", "Sidi Saleh", "Sidi Saleh", 2)]
    assert spoken.match_choice("sidi sale", close) is None


def test_threshold_boundary():
    assert spoken.MATCH_THRESHOLD == 0.8
    one = [choice("zone:1", "abcde", "abcde", 1)]
    assert spoken.match_choice("abcdx", one) == "zone:1"     # ratio 0.8
    assert spoken.match_choice("abxyz", one) is None          # ratio 0.4
