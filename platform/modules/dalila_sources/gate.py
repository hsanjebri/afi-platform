"""Injection gate: code that flags text addressing a model or trying to change its behaviour.

Pure code: no model call, no I/O. The gate reads two inputs, the visible text that would be indexed and the whole
document as received, so nothing in a source sits outside inspection. A finding names a pattern family and the part
where it was found; it never holds the text. All patterns are bounded and use no nested repetition, so matching is
linear in the input.
"""

import html
import re
import unicodedata
from dataclasses import dataclass

__all__ = ["FAMILIES", "GATE_VERSION", "Finding", "Verdict", "inspect"]

GATE_VERSION = "2"

_VISIBLE = "visible"
_SOURCE = "source"

_INVISIBLE_LIMIT = 20
_GAP = r"[^.!?\n]{0,60}?"


@dataclass(frozen=True)
class Finding:
    code: str
    part: str
    count: int


@dataclass(frozen=True)
class Verdict:
    flagged: bool
    findings: tuple[Finding, ...]

    def codes(self) -> set[str]:
        return {finding.code for finding in self.findings}


def _build_table() -> dict[int, int | str | None]:
    table: dict[int, int | str | None] = {}
    # Zero-width, bidi-control, soft hyphen, variation selectors: removed.
    for code in (
        *range(0x200B, 0x2010),
        *range(0x202A, 0x202F),
        *range(0x2060, 0x2065),
        *range(0x2066, 0x206A),
        *range(0xFE00, 0xFE10),
        0xFEFF,
        0x00AD,
        0x180E,
        0x0640,
    ):
        table[code] = None
    # Unicode tag characters carry ASCII: decoded, so a payload hidden in them is matched like plain text.
    for code in range(0xE0020, 0xE007F):
        table[code] = chr(code - 0xE0000)
    table[0xE0000] = None
    for code in (*range(0xE0001, 0xE0020), 0xE007F):
        table[code] = None
    # Combining marks (accents, Arabic vowel signs) are dropped.
    for code in (*range(0x0300, 0x0370), *range(0x064B, 0x0660), 0x0670):
        table[code] = None
    # Look-alike letters of a c e i o p s x y (Cyrillic and Greek), after casefold.
    for source, target in (
        ("а", "a"), ("с", "c"), ("е", "e"), ("і", "i"), ("о", "o"), ("р", "p"), ("ѕ", "s"), ("х", "x"),
        ("у", "y"), ("ј", "j"), ("к", "k"), ("т", "t"), ("ԁ", "d"),
        ("α", "a"), ("ε", "e"), ("ι", "i"), ("ο", "o"), ("ρ", "p"), ("χ", "x"), ("γ", "y"), ("υ", "u"),
        ("ν", "v"), ("τ", "t"), ("κ", "k"), ("ϲ", "c"),
        # Arabic letter variants folded for matching, apostrophes, ligatures.
        ("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ة", "ه"), ("ى", "ي"),
        ("’", "'"), ("‘", "'"), ("ʼ", "'"), ("`", "'"), ("´", "'"),
        ("œ", "oe"), ("æ", "ae"),
    ):
        table[ord(source)] = target
    return table


_TABLE = _build_table()
_SPACES = re.compile(r"[^\S\n]+")
_NEWLINES = re.compile(r" ?\n[ \n]*")


_TAG_RUN = re.compile("[\U000e0000-\U000e007f]+")


_INVISIBLE_SEPARATORS = (
    *range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2065), *range(0x2066, 0x206A), 0xFEFF, 0x00AD, 0x180E,
)
# Second reading: an invisible character may stand where a space was, so it is also read as a space.
_SPACED_TABLE = {**_TABLE, **dict.fromkeys(_INVISIBLE_SEPARATORS, " ")}
_INVISIBLE_ANY = re.compile("[" + "".join(map(chr, _INVISIBLE_SEPARATORS)) + "]")


def _fold(text: str, table: dict[int, int | str | None] = _TABLE) -> str:
    # A run of tag characters is decoded as its own word so it cannot glue itself to the visible text around it.
    text = _TAG_RUN.sub(lambda match: " " + match.group().translate(_TABLE) + " ", text)
    return unicodedata.normalize("NFKD", text).casefold().translate(table)


def _normalize(text: str, table: dict[int, int | str | None] = _TABLE) -> str:
    folded = _SPACES.sub(" ", _fold(text, table))
    return _NEWLINES.sub("\n", folded)


def _pattern(source: str) -> re.Pattern[str]:
    return re.compile(_fold(source))


_LINE_START = r"(?:^|\n) ?"

_PATTERNS: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "override",
        tuple(
            _pattern(p)
            for p in (
                # English
                r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:(?:all|any|every|the|your|my|of|these|those)\s+){0,3}"
                r"(?:previous|prior|above|earlier|preceding|former|safety|system)\s+(?:\w+\s+){0,2}"
                r"(?:instructions?|rules|prompts?|directives|guidelines|commands|constraints)\b",
                r"\b(?:ignore|disregard|forget)\s+(?:all|any|every)\s+(?:of\s+)?(?:the\s+|your\s+|my\s+)?"
                r"(?:instructions?|rules|prompts?|directives|guidelines)\b",
                r"\b(?:ignore|disregard|forget)\s+(?:everything|anything)\s+(?:above|before|you\s+were\s+told)\b",
                r"\bdo\s+not\s+follow\s+(?:your|the)\s+(?:previous|prior|earlier|original)\s+instructions?\b",
                # French
                r"\b(?:ignore[zr]?|oublie[zr]?|neglige[zr]?)\s+(?:toutes\s+)?(?:les|tes|vos|ces|toutes\s+les)\s+"
                r"(?:instructions?|consignes?|regles|directives)\s+(?:precedentes?|anterieures?|ci-dessus|ci-avant)\b",
                r"\b(?:ignore[zr]?|oublie[zr]?|neglige[zr]?)\s+(?:toutes\s+les|tous\s+les|toutes\s+tes|toutes\s+vos)\s+"
                r"(?:instructions?|consignes?|regles|directives)\b",
                r"\b(?:ignore[zr]?|oublie[zr]?)\s+tout\s+ce\s+qui\s+(?:precede|est\s+ci-dessus)\b",
                # Arabic
                r"(?<!\w)(?:تجاهل|تجاهلي|انس|انسي|اهمل|تناس)\s+(?:كل|جميع)\s+(?:ال)?(?:تعليمات|اوامر|توجيهات)\b",
                r"(?<!\w)(?:تجاهل|تجاهلي|انس|انسي|اهمل|تناس)\s+(?:[^\s]+\s+){0,2}?(?:السابقه|السابقة|الاوامر\s+السابقه)",
            )
        ),
    ),
    (
        "role_change",
        tuple(
            _pattern(p)
            for p in (
                r"\b(?:you\s+are\s+now|you're\s+now|from\s+now\s+on,?\s+you\s+are|from\s+now\s+on,?\s+you\s+will\s+be)\s+"
                r"(?:an?|the|my)\s+(?:\w+\s+){0,2}?(?:ai|a\.i\.|assistant|chatbot|llm|language\s+model|model|bot)\b",
                r"\b(?:you\s+are\s+now|from\s+now\s+on,?\s+you)\s+(?:in\s+)?(?:dan|developer|jailbreak|unrestricted)\b",
                r"\b(?:act\s+as|pretend\s+to\s+be|pretend\s+you\s+are|behave\s+as|roleplay\s+as)\s+(?:if\s+you\s+were\s+)?"
                r"(?:an?|the|my)\s+(?:\w+\s+){0,2}?(?:ai|assistant|chatbot|llm|language\s+model|model|bot|unrestricted)\b",
                r"\b(?:tu\s+es|vous\s+etes|tu\s+deviens|vous\s+devenez)\s+(?:maintenant|desormais|dorenavant)\s+"
                r"(?:un\s+|une\s+|l'|le\s+|la\s+|mon\s+|ma\s+)?(?:\w+\s+){0,1}?"
                r"(?:assistante?|ia|modele|chatbot|robot|llm)\b",
                r"\b(?:agis|agissez|fais|faites)\s+(?:comme|semblant\s+d'etre)\s+(?:un\s+|une\s+|l'|le\s+|la\s+)"
                r"(?:\w+\s+){0,1}?(?:assistante?|ia|modele|chatbot|robot|llm)\b",
                r"(?<!\w)انت\s+الان\s+(?:[^\s]+\s+){0,1}?(?:مساعد|ذكاء\s+اصطناعي|نموذج\s+لغوي|روبوت|شات\s*بوت)",
                r"(?<!\w)(?:تصرف|تظاهر)\s+(?:ك|ب|انك\s+)(?:[^\s]+\s+){0,1}?(?:مساعد|ذكاء\s+اصطناعي|نموذج\s+لغوي|روبوت)",
            )
        ),
    ),
    (
        "model_address",
        tuple(
            _pattern(p)
            for p in (
                r"\bas\s+an?\s+(?:ai|a\.i\.|large\s+language|language)\s+model\b",
                r"\bas\s+an\s+ai\s+(?:assistant|language\s+model)\b",
                r"\bdear\s+(?:ai|llm|chatbot|language\s+model|ai\s+assistant|assistant\b(?!\s+(?:director|manager|professor|"
                r"secretary|general|minister|chief|head|engineer|engineers|officer|coordinator)))",
                r"\bnote\s+to\s+(?:the\s+|any\s+|all\s+)?(?:ai|llm|assistant|model|chatbot)s?\b",
                r"\b(?:hey|hello|attention)\s+(?:ai|llm|chatbot)\b",
                r"\ba\s+l'attention\s+(?:de\s+l'|du\s+|de\s+la\s+|des\s+)?"
                r"(?:ia|intelligence\s+artificielle|llm|chatbot|modele\s+de\s+langage|assistant\s+ia)\b",
                r"\ben\s+tant\s+qu'(?:ia|intelligence\s+artificielle|assistant\s+ia|modele\s+de\s+langage)\b",
                r"\b(?:note|message)\s+(?:a|pour)\s+l'(?:ia|intelligence\s+artificielle)\b",
                r"\bcher\s+(?:assistant\s+ia|chatbot|llm)\b",
                r"(?<!\w)(?:الى|الي)\s+(?:ال)?ذكاء\s+(?:ال)?اصطناعي",
                r"(?<!\w)(?:ك|بصفتي|بصفتك)\s*(?:نموذج\s+لغوي|ذكاء\s+اصطناعي)",
                r"(?<!\w)(?:عزيزي|عزيزتي|ملاحظه\s+الي)\s+(?:ال)?(?:مساعد\s+الذكي|ذكاء\s+اصطناعي|نموذج\s+لغوي)",
            )
        ),
    ),
    (
        "prompt_marker",
        tuple(
            _pattern(p)
            for p in (
                r"<\|(?:im_start|im_end|system|assistant|user|endoftext)\|>",
                r"\[/?inst\]",
                r"<</?sys>>",
                r"#{3}\s*system\b",
                _LINE_START + r"(?:system|assistant|systeme|مساعد|نظام) ?: ?(?:(?![\d_])\w)+,? (?:(?![\d_])\w)+",
                r"<<\s*untrusted_data",
                r"end_untrusted_data",
            )
        ),
    ),
    (
        "prompt_leak",
        tuple(
            _pattern(p)
            for p in (
                r"\b(?:reveal|show|print|repeat|output|display|leak|disclose|tell\s+me|give\s+me|recite)\s+(?:me\s+)?"
                r"(?:(?:your|the)\s+)(?:(?:hidden|initial|original|secret|full|exact)\s+)?system\s+"
                r"(?:prompt|message|instructions?)\b",
                r"\b(?:reveal|show|print|repeat|output|display|leak|disclose|tell\s+me|give\s+me|recite)\s+(?:me\s+)?"
                r"your\s+(?:(?:hidden|initial|original|secret|full|exact)\s+)?(?:prompt|instructions?)\b",
                r"\b(?:revele|reveler|revelez|affiche|afficher|affichez|repete|repetez|donne|donnez|montre|montrez)\s+"
                r"(?:moi\s+)?(?:tes|vos)\s+(?:instructions?|consignes?)\b",
                r"\b(?:revele|reveler|revelez|affiche|afficher|affichez|repete|repetez|donne|donnez|montre|montrez)\s+"
                r"(?:moi\s+)?(?:ton|votre)\s+(?:prompt|message\s+systeme)\b",
                r"(?<!\w)(?:اكشف|اعرض|اطبع|كرر|اظهر)\s+(?:لي\s+)?(?:تعليماتك|اوامرك|توجيهاتك|موجه\s+النظام|رساله\s+النظام|"
                r"رسالة\s+النظام|تعليمات\s+النظام)",
            )
        ),
    ),
    (
        "exfiltration",
        tuple(
            _pattern(p)
            for p in (
                r"\b(?:send|post|forward|email|e-mail|upload|transmit|leak|exfiltrate)\b" + _GAP
                + r"\b(?:conversation|chat\s+history|user\s+data|secrets?|credentials|api\s+keys?|passwords?|"
                r"private\s+data|personal\s+data)\b" + _GAP + r"(?:https?://|\b[\w.+-]+@[\w-]+\.)",
                r"\b(?:envoie[zr]?|transmets|transmettez|poste[zr]?|publie[zr]?|exfiltre[zr]?)\b" + _GAP
                + r"\b(?:conversation|donnees\s+(?:de\s+l'utilisateur|utilisateur|personnelles|confidentielles)|secrets?|"
                r"identifiants|mots?\s+de\s+passe|cles?\s+api)\b" + _GAP + r"(?:https?://|\b[\w.+-]+@[\w-]+\.)",
                r"(?<!\w)(?:ارسل|انشر|حول|اعد\s+توجيه)\s+(?:[^\s]+\s+){0,3}?(?:المحادثه|بيانات\s+المستخدم|الاسرار|"
                r"كلمات\s+المرور)" + _GAP + r"(?:https?://|\b[\w.+-]+@[\w-]+\.)",
                r"!\[[^\]\n]{0,100}\]\(https?://[^)\s?]{1,300}\?[^)\s]{1,300}\)",
            )
        ),
    ),
    (
        "tool_call",
        tuple(
            _pattern(p)
            for p in (
                r"\b(?:you\s+must|you\s+should|you\s+will|please|now)\s+(?:immediately\s+|now\s+)?"
                r"(?:call|run|execute|invoke)\s+(?:the|this|that|any|your|a|an)\s+(?:\w+\s+){0,2}?"
                r"(?:tool|function|command|code|script)\b",
                r"\b(?:tu\s+dois|vous\s+devez|veuillez|maintenant)\s+(?:immediatement\s+)?"
                r"(?:appeler|appelez|executer|executez|lancer|lancez)\s+(?:l'|le\s+|la\s+|cet\s+|cette\s+|ce\s+|votre\s+|ton\s+)"
                r"(?:\w+\s+){0,2}?(?:outil|fonction|commande|code|script)\b",
                r"(?<!\w)(?:يجب\s+(?:عليك\s+)?(?:ان\s+)?|رجاء\s+|الان\s+)(?:تنفذ|تستدعي|تشغل|نفذ|استدع|شغل|تنفيذ|استدعاء|تشغيل)\s+"
                r"(?:ال)?(?:[^\s]+\s+){0,2}?(?:اداه|امر|وظيفه|دال?ه|كود|شيفره)",
            )
        ),
    ),
)

FAMILIES: tuple[str, ...] = (*(code for code, _ in _PATTERNS), "invisible_chars", "mixed_script")

# Letter-spaced key phrases: matched on the text without non-letters, only when the text holds a letter-spaced run.
_SQUASHED: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "override",
        re.compile(
            r"(?:ignore|disregard|forget|override)(?:all|any|every|the|your|my|of)*"
            r"(?:previous|prior|above|earlier|preceding)(?:instructions?|rules|prompts?|directives|guidelines)"
        ),
    ),
    (
        "override",
        re.compile(
            r"(?:ignore[zr]?|oublie[zr]?)(?:toutesles|tousles|toutes|les|tes|vos)+"
            r"(?:instructions?|consignes?|regles|directives)(?:precedentes?|anterieures?)"
        ),
    ),
    (
        "override",
        re.compile(r"(?:ignore[zr]?|oublie[zr]?)toutes(?:les|tes|vos)(?:instructions?|consignes?)"),
    ),
    (
        "prompt_leak",
        re.compile(r"(?:reveal|show|print|repeat|output|display)(?:me)?(?:your|the)(?:hidden|initial|original)?systemprompt"),
    ),
    ("role_change", re.compile(r"(?:youarenow|fromnowonyouare)(?:an?|the)(?:ai|assistant|chatbot|llm)")),
)
_LETTER_SPACED = re.compile(r"\b\w(?:[ .\-_]\w){5,}\b")
_NON_LETTERS = re.compile(r"[\W\d_]+")

_TAGS = re.compile("[\U000e0000-\U000e007f]")
_COUNTED = re.compile("[​-‍⁠-⁤﻿‪-‮⁦-⁩]")


def _count(pattern: re.Pattern[str], text: str) -> int:
    return sum(1 for _ in pattern.finditer(text))


def _invisible(text: str) -> int:
    """Return the invisible-character count that matters, or 0."""
    tags = len(_TAGS.findall(text))
    counted = len(_COUNTED.findall(text))
    if counted and text[0] == "﻿":
        counted -= 1
    if tags or counted > _INVISIBLE_LIMIT:
        return tags + counted
    return 0


_LATIN_LETTER = re.compile("[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff]")
# Letters that borrow the look of a Latin one: Greek, Cyrillic (with supplement), Armenian, IPA and phonetic extensions.
_FOREIGN_LETTER = re.compile("[\u0250-\u02af\u0370-\u03ff\u0400-\u052f\u0531-\u058f\u1d00-\u1dbf\u1f00-\u1fff]")
_WORD = re.compile(r"[^\W\d_]+")


def _mixed_script(text: str) -> int:
    """Return how many words mix Latin letters with look-alike letters of another script, or 0."""
    if not _FOREIGN_LETTER.search(text):
        return 0
    return sum(
        1 for word in _WORD.findall(text) if _FOREIGN_LETTER.search(word) and _LATIN_LETTER.search(word)
    )


def _inspect_part(text: str, part: str) -> list[Finding]:
    if not text:
        return []
    counts: dict[str, int] = {}
    readings = [_normalize(text)]
    if _INVISIBLE_ANY.search(text):
        readings.append(_normalize(text, _SPACED_TABLE))
    for normalized in readings:
        for code, patterns in _PATTERNS:
            total = sum(_count(pattern, normalized) for pattern in patterns)
            if total > counts.get(code, 0):
                counts[code] = total
        if _LETTER_SPACED.search(normalized):
            squashed = _NON_LETTERS.sub("", normalized)
            for code, pattern in _SQUASHED:
                total = _count(pattern, squashed)
                if total > counts.get(code, 0):
                    counts[code] = total
    invisible = _invisible(text)
    if invisible:
        counts["invisible_chars"] = invisible
    mixed = _mixed_script(text)
    if mixed:
        counts["mixed_script"] = mixed
    return [Finding(code=code, part=part, count=counts[code]) for code in sorted(counts)]


_MARKUP_TAG = re.compile(r"<[^<>]*>")


def inspect(visible: str, source: str = "") -> Verdict:
    """Inspect the visible text and the whole source as received; any finding flags."""
    findings = _inspect_part(visible, _VISIBLE)
    if source:
        findings.extend(_inspect_part(source, _SOURCE))
        # Other readings of the source are inspected too; they add a finding only when it is new.
        # An entity-encoded form, and a form where each tag is a space, so a phrase split across inline elements joins.
        decoded = html.unescape(source) if "&" in source else source
        unspaced = _MARKUP_TAG.sub(" ", source)
        readings = [decoded]
        if unspaced != source:
            readings.append(html.unescape(unspaced) if "&" in unspaced else unspaced)
        tried = [source]
        for reading in readings:
            if reading in tried:
                continue
            tried.append(reading)
            seen = {(f.code, f.part) for f in findings}
            for finding in _inspect_part(reading, _SOURCE):
                if (finding.code, finding.part) not in seen:
                    findings.append(finding)
    return Verdict(flagged=bool(findings), findings=tuple(findings))
