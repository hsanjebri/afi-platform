"""dalila_conversation spoken turn (#34): a visitor's transcript becomes a button or a typed surface, then the
reply is spoken in Dalila's voice.

Everything here is code. The transcript is matched against the labels of the buttons offered at the current step
(`match_choice`): speech recognition misspells names ("Sidi Salehem" for Sidi Salem), so a window of words as
long as the label is compared with it (similarity at least `MATCH_THRESHOLD`; the digits of a label must be said
exactly; a lot button is also met by its bare number, « A1 » for « Lot A1 »). One clear best button is that button; none, or two within `MATCH_MARGIN`, and the words go in as the typed surface, which the
turn reads as it reads typed text (`parse.read_area` at the area step, `restate` elsewhere). The reply is the
turn's own reply, spoken through the voice module at level `public` (the screen shows it to anyone) with the
`dalila` voices in the language of the reply (`ConverseReply.language`); a language with no configured voice (German,
Turkish) gives no audio, never a voice of another language; a refused or failed synthesis leaves the reply as text,
never an error.
"""
import base64
import logging
import re
import unicodedata
from difflib import SequenceMatcher

from modules.dalila_conversation.contract import (
    RESTART_KEY, ChoiceOption, ConverseReply, ConverseRequest, ResumeRequest, SpokenReply, SpokenRequest,
)
from modules.voice import contract as voice

log = logging.getLogger("afi.dalila_conversation.spoken")

_ARABIC_PROCLITICS = ("", "ال", "وال", "بال", "لل", "و", "ب", "ل", "ف")
_MARKS = re.compile(r"[ً-ٰٟـ]")  # harakat, superscript alef, tatweel
_NOT_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_ARABIC = re.compile(r"[؀-ۿ]")


def normalise(text: str) -> str:
    """Lower case, accents and harakat removed, alef forms, taa marbuta and alef maqsura folded, punctuation and
    repeated spaces removed."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    plain = _MARKS.sub("", plain).lower()
    plain = re.sub("[أإآٱ]", "ا", plain).replace("ة", "ه").replace("ى", "ي")
    return " ".join(_NOT_WORD.sub(" ", plain).split())


MATCH_THRESHOLD = 0.8
MATCH_MARGIN = 0.1
_DIGITS = re.compile(r"\d+")


def _forms(label: str) -> set[str]:
    base = normalise(label)
    if not base:
        return set()
    if _ARABIC.match(base):
        return {p + base for p in _ARABIC_PROCLITICS}
    return {base}


def _score(said_words: list[str], form: str) -> float:
    """The best similarity between `form` and any window of as many words of the transcript."""
    words = form.split()
    size = len(words)
    best = 0.0
    for start in range(0, max(0, len(said_words) - size) + 1):
        window = " ".join(said_words[start:start + size])
        if _DIGITS.findall(window) != _DIGITS.findall(form):
            continue
        best = max(best, 1.0 if window == form else SequenceMatcher(None, window, form).ratio())
    return best


def _option_forms(choice: ChoiceOption) -> set[str]:
    """Every form a button answers to: its labels, and for a lot button the last word of each label (its number)."""
    forms = {form for label in choice.labels.values() for form in _forms(label)}
    if choice.key.startswith("lot:"):
        forms |= {form for label in choice.labels.values() for form in _forms(label.split()[-1])}
    return forms


def match_choice(transcript: str, choices: list[ChoiceOption]) -> str | None:
    """The key of the one offered button whose label (French or Arabic) the transcript says; None when no button
    reaches `MATCH_THRESHOLD`, or when the runner-up is within `MATCH_MARGIN` of the best. The restart button is
    never chosen by voice. A lot button is also met by its bare number (« A1 » or « 05 » for « Lot A1 »)."""
    said_words = normalise(transcript).split()
    if not said_words:
        return None
    scores = sorted(
        ((max((_score(said_words, form) for form in _option_forms(c)), default=0.0), c.key)
         for c in choices if c.key != RESTART_KEY),
        reverse=True)
    if not scores or scores[0][0] < MATCH_THRESHOLD:
        return None
    if len(scores) > 1 and scores[1][0] >= MATCH_THRESHOLD and scores[0][0] - scores[1][0] < MATCH_MARGIN:
        return None
    return scores[0][1]


def _speak(reply: ConverseReply) -> tuple[str | None, str | None]:
    text = reply.text.strip()
    if not text or len(text) > voice.get_voice_settings().max_reply_chars:
        return None, None
    try:
        audio = voice.synthesize(text, reply.language, level="public", product="dalila")
    except Exception as error:  # a refused or failed synthesis keeps the text reply
        log.warning("spoken reply not synthesised error=%s", type(error).__name__)
        return None, None
    if audio is None:
        return None, None
    return base64.b64encode(audio.audio).decode("ascii"), audio.mime_type


def converse_spoken(request: SpokenRequest, *, converse, resume) -> SpokenReply:
    """One spoken turn. `converse` and `resume` are the contract's, passed in so the turn stays the same code."""
    if request.conversation_id is not None:
        current = resume(ResumeRequest(device_id=request.device_id, conversation_id=request.conversation_id,
                                       language=request.language))
    else:
        current = converse(ConverseRequest(device_id=request.device_id, choice=RESTART_KEY,
                                           language=request.language, channel=request.channel))
    key = match_choice(request.transcript, current.choices)
    turn = ConverseRequest(device_id=request.device_id, conversation_id=current.conversation_id,
                           language=request.language, channel=request.channel,
                           **({"choice": key} if key is not None else {"text": request.transcript}))
    reply = converse(turn)
    audio, mime = _speak(reply)
    return SpokenReply(reply=reply, matched_choice=key, audio_b64=audio, audio_mime=mime, spoken=audio is not None)
