"""Outbound guards on the morning briefing text (#88): allowed at internal, no amount, no bidder, no long digit run."""
import re

from modules.guards import contract as guards
from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.tests.morning_helpers import AMOUNT, AWARDEE, facts


def test_text_passes_real_outbound_scan_at_internal():
    text = mb.compose_morning_briefing(facts()).text
    scan = guards.scan_outbound(guards.OutboundScanRequest(
        text=text, task="voice.speak", model="azure.tts", clearance="internal", level="internal"))
    assert scan.allowed is True, (scan.reasons, scan.findings)


def test_no_amount_and_no_8_digit_run():
    text = mb.compose_morning_briefing(facts()).text
    assert re.search(r"\d{8}", text) is None
    for word in ("DT", "kDT", "dinar"):
        assert word not in text


def test_fixture_bidder_name_and_amount_never_in_text():
    text = mb.compose_morning_briefing(facts()).text
    assert AWARDEE not in text
    assert str(AMOUNT) not in text and "1234567" not in text
