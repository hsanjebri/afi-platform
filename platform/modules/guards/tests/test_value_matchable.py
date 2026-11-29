"""`value_matchable` mirrors the detector: a known value under 2 characters is skipped, so it is not matchable."""
from modules.guards.contract import OutboundScanRequest, redact_personal_data, scan_outbound, value_matchable


def test_one_character_known_value_is_not_matchable():
    assert value_matchable("A") is False
    assert value_matchable("") is False
    assert value_matchable("  ") is False


def test_two_character_known_value_is_matchable():
    assert value_matchable("Al") is True
    assert value_matchable("Ali Ben") is True


def test_matchable_agrees_with_what_redaction_does():
    text = "Contact Zorro about it."
    assert "Zorro" not in redact_personal_data(text, ["Zorro"]).text
    assert redact_personal_data("a b", ["a"]).text == "a b" and value_matchable("a") is False
    request = OutboundScanRequest(text="Zorro Zorro", task="proc.gen", model="fake.a", clearance="confidential",
                                  level="internal", known_names=["Zorro"])
    assert value_matchable("Zorro") and not scan_outbound(request).allowed
