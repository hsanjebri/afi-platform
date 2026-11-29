import pytest

from modules.guards import scanner
from modules.guards.tests.timing import bounded
from modules.guards.contract import (
    MAX_KNOWN_VALUE_CHARS,
    MAX_KNOWN_VALUES,
    MAX_MATCH_CANDIDATES,
    MAX_TEXT_CHARS,
    OutboundScan,
    OutboundScanRequest,
)

BIDDER = "Societe Fictive Omega"


def req(text, level="public", clearance="confidential", **kw):
    return OutboundScanRequest(text=text, task="proc.test", model="fake-model", clearance=clearance, level=level, **kw)


def test_clean_public_text_allowed():
    result = scanner.scan(req("Le delai est de 30 jours.", clearance="public"))
    assert result.allowed and result.level == "public" and result.findings == [] and result.reasons == []


def test_undeclared_level_is_confidential():
    result = scanner.scan(req("Texte neutre.", level=None, clearance="internal"))
    assert not result.allowed and result.level == "confidential"
    assert result.reasons == ["level_above_clearance"]
    assert scanner.scan(req("Texte neutre.", level=None, clearance="confidential")).allowed


@pytest.mark.parametrize("declared", ["public", "internal", "confidential", "personal"])
def test_level_is_never_below_declared(declared):
    result = scanner.scan(req("Texte neutre.", level=declared, clearance="confidential"))
    order = ["public", "internal", "confidential", "personal"]
    assert order.index(result.level) >= order.index(declared)
    assert result.allowed == (declared != "personal")


def test_amount_raises_internal_to_confidential():
    result = scanner.scan(req("Montant 5 000 DT", level="internal", clearance="internal"))
    assert result.level == "confidential" and not result.allowed
    assert [f.kind for f in result.findings] == ["amount"]
    assert result.reasons == ["level_above_clearance"]


def test_known_bidder_refused_for_internal():
    result = scanner.scan(req(f"Offre de {BIDDER}.", level="internal", clearance="internal", known_bidders=[BIDDER]))
    assert not result.allowed and [f.kind for f in result.findings] == ["bidder_name"]


def test_homoglyph_bidder_refused_for_internal():
    text = "Offre de Soci\u0435t\u0435 Fictive \u041em\u0435g\u0430."  # Cyrillic look-alikes
    result = scanner.scan(req(text, level="internal", clearance="internal", known_bidders=[BIDDER]))
    assert not result.allowed and [f.kind for f in result.findings] == ["bidder_name"]


def test_spaced_identifier_refused_even_when_declared_public():
    result = scanner.scan(req("CIN ٠٠٠٠-٠٠٠٠", level="public", clearance="confidential"))
    assert not result.allowed and result.level == "personal"
    assert [f.kind for f in result.findings] == ["cin"]
    assert "personal_data_found" in result.reasons


def test_personal_data_refused_even_for_confidential_clearance():
    result = scanner.scan(req("ecrire a fake.person@example.invalid", level="public", clearance="confidential"))
    assert not result.allowed and result.level == "personal"
    assert result.reasons == ["personal_data_found", "level_above_clearance"]


def test_confidential_document_id_is_confidential():
    result = scanner.scan(req("voir DOC-FICTIF-ALPHA", level="public", clearance="internal",
                              confidential_document_ids=["DOC-FICTIF-ALPHA"]))
    assert result.level == "confidential" and not result.allowed


def test_limits_at_the_boundary():
    assert scanner.scan(req("a" * MAX_TEXT_CHARS)).allowed
    over = scanner.scan(req("a" * (MAX_TEXT_CHARS + 1)))
    assert not over.allowed and over.reasons == ["input_too_large"] and over.level == "confidential"

    assert scanner.scan(req("x", known_bidders=[f"v{chr(97 + i % 26)}{chr(97 + i // 26)}q" for i in range(MAX_KNOWN_VALUES)])).allowed
    many = scanner.scan(req("x", known_bidders=["abc"] * (MAX_KNOWN_VALUES + 1)))
    assert not many.allowed and many.reasons == ["known_values_over_limit"]

    assert scanner.scan(req("x", known_names=["b" * MAX_KNOWN_VALUE_CHARS])).allowed
    long = scanner.scan(req("x", known_names=["b" * (MAX_KNOWN_VALUE_CHARS + 1)]))
    assert not long.allowed and long.reasons == ["known_values_over_limit"]


def test_match_budget_refuses():
    text = "a" * 5_000
    values = ["aa", "aaa", "aaaa", "aaaaa", "aaaaaa"]
    result = scanner.scan(req(text, known_bidders=values))
    assert MAX_MATCH_CANDIDATES < 5 * 5_000
    assert not result.allowed and result.reasons == ["input_too_complex"] and result.level == "confidential"


def test_internal_error_is_a_refusal(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("Fakename Alpha secret")

    monkeypatch.setattr(scanner.detectors, "detect", boom)
    result = scanner.scan(req("Texte neutre.", level="public"))
    assert isinstance(result, OutboundScan)
    assert not result.allowed and result.level == "confidential" and result.reasons == ["scanner_error"]


def test_guards_tokens_are_never_findings():
    text = "[BIDDER_A] [PERSON_B] [AMOUNT_C] [REF_D] [CIN] [RNE] [PHONE] [EMAIL] [NAME] [BIDDER_AA]"
    text += " <<UNTRUSTED_DATA id=ABCDEFGHIJKLMNOP source=\"x\">>"
    result = scanner.scan(req(text, clearance="public"))
    assert result.findings == [] and result.allowed


def test_findings_carry_no_text():
    marker = "fake.person@example.invalid"
    result = scanner.scan(req(f"a {marker} b"))
    assert result.findings
    assert marker not in repr(result) and marker not in result.model_dump_json()
    assert set(result.findings[0].model_dump()) == {"kind", "start", "end"}


@pytest.mark.parametrize("char", ["\ufdfa", "\ufdfb"])
def test_nfkc_expanding_input_is_bounded(char):
    with bounded(hex(ord(char))):  # a multiple of the reference workload, then the hard limit
        result = scanner.scan(req(char * 200_000, known_names=["Fakename Alpha"]))
    assert result.allowed or result.reasons


@pytest.mark.parametrize(
    "text",
    ["5 DT " * 40_000, "1,000 DT " * 20_000, "DT 1,000 " * 20_000, "1 " * 90_000, "dt " * 60_000],
)
def test_dense_amount_inputs_are_bounded(text):
    with bounded(text[:10]):  # a multiple of the reference workload, then the hard limit
        result = scanner.scan(req(text, known_bidders=[BIDDER]))
    assert result.allowed or result.reasons


def test_normalised_text_over_the_cap_is_refused():
    result = scanner.scan(req("\ufdfa" * 20_000))
    assert not result.allowed and result.reasons == ["input_too_complex"]


def test_filler_and_whitespace_run_inside_identifier_are_personal():
    for text in ("CIN 0000\u31640000", "CIN 0000\u28000000", "CIN 0000   0000", "CIN 0000\n0000"):
        result = scanner.scan(req(text, level="public", clearance="confidential"))
        assert "personal_data_found" in result.reasons, repr(text)


def test_mademoiselle_name_is_personal():
    result = scanner.scan(req("Mademoiselle Fakename Alpha", level="public", clearance="confidential"))
    assert "personal_data_found" in result.reasons


def test_list_phone_is_a_personal_finding():
    result = scanner.scan(req("Tel 25 | 555 | 777", level="public", clearance="confidential"))
    assert not result.allowed and result.level == "personal"
    assert [f.kind for f in result.findings] == ["phone"]
    assert "personal_data_found" in result.reasons


def test_dense_list_inputs_are_bounded():
    for text in ("1, " * 60_000, "1 | " * 45_000, "+1, " * 45_000, "25, 555, 777 x " * 12_000):
        with bounded(text[:8]):
            scanner.scan(req(text, level="public", clearance="confidential"))
