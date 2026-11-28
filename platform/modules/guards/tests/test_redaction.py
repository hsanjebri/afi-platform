import pytest

from modules.guards import scanner
from modules.guards.contract import (
    MAX_KNOWN_VALUES,
    MAX_REDACTION_PASSES,
    MAX_TEXT_CHARS,
    GuardsRefused,
    OutboundScanRequest,
)
from modules.guards.detectors import Detection
from modules.guards.tests.timing import bounded

PERSONAL = {"cin", "rne", "phone", "email", "person_name"}


def personal_findings(text, names=None):
    request = OutboundScanRequest(
        text=text, task="proc.test", model="m", clearance="confidential", level="public",
        known_names=names or [],
    )
    return [f for f in scanner.scan(request).findings if f.kind in PERSONAL]


def test_email_latin():
    r = scanner.redact("ecrire a fake.person@example.invalid svp")
    assert r.text == "ecrire a [EMAIL] svp" and r.removed == {"email": 1}


def test_email_obfuscated_at():
    r = scanner.redact("fake.person[at]example.invalid")
    assert r.text == "[EMAIL]"


def test_phone_latin_and_arabic():
    assert scanner.redact("Tel +216 99 000 000.").text == "Tel [PHONE]."
    assert scanner.redact("الهاتف +٢١٦ ٩٩ ٠٠٠ ٠٠٠").text == "الهاتف [PHONE]"


def test_cin_plain_spaced_hyphenated():
    assert scanner.redact("CIN 00000000").text == "CIN [CIN]"
    assert scanner.redact("CIN 0000 0000").text == "CIN [CIN]"
    assert scanner.redact("CIN 0000-0000").text == "CIN [CIN]"


def test_cin_arabic_indic():
    assert scanner.redact("رقم ٠٠٠٠-٠٠٠٠").text == "رقم [CIN]"
    assert scanner.redact("رقم ۰۰۰۰۰۰۰۰").text == "رقم [CIN]"


def test_cin_zero_width_split():
    r = scanner.redact("CIN 0000​0000")
    assert r.text == "CIN [CIN]" and r.removed == {"cin": 1}


def test_rne():
    assert scanner.redact("RNE 0000000Z").text == "RNE [RNE]"


def test_name_after_honorific_latin():
    assert scanner.redact("Contact M. Zorglub Testeur demain").text == "Contact M. [NAME] demain"


def test_name_after_honorific_arabic():
    r = scanner.redact("السيد فلان الفلاني حضر")
    assert "فلان" not in r.text and "[NAME]" in r.text and r.removed == {"name": 1}


def test_known_name_and_homoglyph_known_name():
    assert scanner.redact("Zorglub Testeur a signe", ["Zorglub Testeur"]).text == "[NAME] a signe"
    homoglyph = "Zorglub Tеstеur a signe"  # Cyrillic e
    assert scanner.redact(homoglyph, ["Zorglub Testeur"]).text == "[NAME] a signe"


def test_overlapping_name_and_email():
    text = "Fakename Alpha.person@example.invalid"
    r = scanner.redact(text, ["Fakename Alpha"])
    assert r.text == "[EMAIL]" and r.removed == {"email": 1}
    assert personal_findings(r.text, ["Fakename Alpha"]) == []


@pytest.mark.parametrize("text,names", [
    ("Fakename Alpha.person@example.invalid", ["Fakename Alpha"]),
    ("M. Zorglub Testeur, CIN 0000 0000, +216 99 000 000", []),
    ("Fakename Alpha 00000000", ["Fakename Alpha"]),
    ("rien a retirer ici", []),
])
def test_redaction_is_idempotent(text, names):
    once = scanner.redact(text, names)
    twice = scanner.redact(once.text, names)
    assert twice.text == once.text and twice.removed == {}


def test_non_convergence_is_refused(monkeypatch):
    calls = []

    def always(text, **kw):
        calls.append(text)
        return [Detection("cin", 0, 1)]

    monkeypatch.setattr(scanner.detectors, "detect", always)
    with pytest.raises(GuardsRefused) as info:
        scanner.redact("Fakename Alpha 12345678")
    assert len(calls) == MAX_REDACTION_PASSES
    assert info.value.__cause__ is None and "Fakename" not in str(info.value)


def test_redacted_text_has_no_personal_findings():
    text = "M. Zorglub Testeur, fake.person@example.invalid, +216 99 000 000, CIN ٠٠٠٠-٠٠٠٠, RNE 0000000Z"
    r = scanner.redact(text)
    assert personal_findings(r.text) == []
    for token in ("Zorglub", "example.invalid", "000 000", "0000000Z"):
        assert token not in r.text


def test_counts_per_kind():
    text = "M. Zorglub Testeur CIN 00000000 RNE 0000000Z +216 99 000 000 a@example.invalid b@example.invalid"
    r = scanner.redact(text)
    assert r.removed == {"name": 1, "cin": 1, "rne": 1, "phone": 1, "email": 2}


def test_amounts_are_not_redacted():
    text = "Montant 5 000 DT"
    r = scanner.redact(text)
    assert r.text == text and r.removed == {}


def test_empty_text():
    r = scanner.redact("")
    assert r.text == "" and r.removed == {}


def test_over_limit_is_refused():
    assert scanner.redact("a" * MAX_TEXT_CHARS).removed == {}
    with pytest.raises(GuardsRefused):
        scanner.redact("a" * (MAX_TEXT_CHARS + 1))
    with pytest.raises(GuardsRefused):
        scanner.redact("x", ["abc"] * (MAX_KNOWN_VALUES + 1))


def test_too_complex_is_refused():
    with pytest.raises(GuardsRefused) as info:
        scanner.redact("a" * 5_000, ["aa", "aaa", "aaaa", "aaaaa", "aaaaaa"])
    assert info.value.__cause__ is None and info.value.__context__ is None


@pytest.mark.parametrize("filler", ["\u3164", "\u2800", "\uffa0", "\u115f", "\u1160", "\u17b4", "\u17b5"])
def test_cin_with_invisible_filler_is_redacted(filler):
    r = scanner.redact(f"CIN 0000{filler}0000 fin")
    assert r.text == "CIN [CIN] fin" and r.removed == {"cin": 1}


@pytest.mark.parametrize("gap", ["   ", "\t\t\t", "\n", "\r\n", "   \n", "\n\n", "\r\n\r\n"])
def test_cin_with_whitespace_run_is_redacted(gap):
    r = scanner.redact(f"CIN 0000{gap}0000 fin")
    assert r.text == "CIN [CIN] fin" and r.removed == {"cin": 1}


@pytest.mark.parametrize("gap", ["    ", "\t\t\t\t", "\n\n\n", " " * 17, " " * 200])
def test_whitespace_run_longer_than_the_bound_ends_a_number(gap):
    text = f"CIN 0000{gap}0000 fin"
    assert scanner.redact(text).text == text


@pytest.mark.parametrize("honorific", ["Mademoiselle", "Mlle", "Pr", "Madame", "Mrs", "Me"])
def test_name_after_every_long_honorific_is_redacted(honorific):
    r = scanner.redact(f"{honorific} Fakename Alpha")
    assert r.text == f"{honorific} [NAME]" and r.removed == {"name": 1}


@pytest.mark.parametrize("char", ["\ufdfa", "\ufdfb"])
def test_nfkc_expanding_input_is_refused_or_fast(char):
    with bounded(hex(ord(char))):  # a multiple of the reference workload, then the hard limit
        try:
            scanner.redact(char * 200_000, known_names=["Fakename Alpha"])
        except GuardsRefused:
            pass


def test_list_phone_is_redacted():
    r = scanner.redact("Tel 25, 555, 777.")
    assert r.text == "Tel [PHONE]." and r.removed == {"phone": 1}
    assert scanner.redact("Contact | +216 | 25 | 555 | 777 |").text == "Contact | [PHONE] |"
    assert scanner.redact("Ligne 12, 25, 555, 777").text == "Ligne 12, [PHONE]"


def test_number_list_is_not_redacted():
    text = "Quantités : 2024, 2025, 2026 ; lots 10, 200, 300."
    r = scanner.redact(text)
    assert r.text == text and r.removed == {}


def test_list_phone_redaction_is_idempotent():
    r = scanner.redact("25 | 555 | 777 et 99, 000, 000")
    assert r.removed == {"phone": 2}
    again = scanner.redact(r.text)
    assert again.text == r.text and again.removed == {}


def test_dense_list_input_is_redacted_within_bound():
    with bounded("dense_list_redact"):
        r = scanner.redact("25 | 555 | 777 x " * 11_000)
    assert r.text.count("[PHONE]") == 11_000
    assert not any(c.isdigit() for c in r.text)


def test_gap_probe_across_a_paragraph_is_not_one_finding():
    left = "Tel 25" + " " * 1100
    text = left + "\n\n555 777"
    assert scanner.redact(text).text == text
    assert scanner.redact(left).text == left


def test_list_phone_split_by_a_blank_line_is_redacted_in_a_cut_window():
    # the indexer cuts at a blank line and redacts the 1,024 characters around the cut as one text
    before = ("lorem ipsum " * 100)[:500] + "25,"
    after = "555, 777 " + ("dolor sit " * 100)
    window = (before + "\n\n" + after)[:1024 + 1]
    assert len(window) >= 1024
    r = scanner.redact(window)
    assert "[PHONE]" in r.text and r.removed == {"phone": 1}
    assert not any(c.isdigit() for c in r.text)
