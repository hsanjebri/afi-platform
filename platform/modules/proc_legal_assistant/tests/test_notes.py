import ast
import itertools
import json
import unicodedata
from pathlib import Path

import pytest

from modules.agent.contract import AgentReply
from modules.proc_legal_assistant import notes
from modules.proc_legal_assistant.notes import (
    BY_ID, MAX_NOTES, NONE_ROUTE, NOTES, NoteContext, build_round_spec, candidates, select_notes,
)

EXAMPLES = ["Retenez un marché négocié", "L'article premier fait foi", "la voie applicable est le gré à gré",
            "article un, version alpha", "Le délai est d'un mois", "Optez pour le négocié"]
ALL_IDS = [n.id for n in NOTES]
ARABIC = range(0x0600, 0x0700)


class Runner:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, spec, request):
        self.calls.append((spec, request))
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def reply(route=None, outcome="out_of_scope", text="x"):
    return AgentReply(text=text, outcome=outcome, route=route)


def test_model_strings_never_reach_answer():
    for example in EXAMPLES:
        for text, route in [(example, "confirm_rules"), ("fixed", example), (example, example)]:
            runner = Runner(reply(route, text=text), reply(route, text=text))
            sel = select_notes("question", ALL_IDS, "fr", runner)
            dumped = json.dumps(sel.model_dump(), ensure_ascii=False)
            assert example not in dumped
            assert all(i in BY_ID for i in sel.ids)
            if route == example:
                assert sel.ids == []
            else:
                assert sel.ids == ["confirm_rules"]
            assert {BY_ID[i].text["fr"] for i in sel.ids} <= {n.text["fr"] for n in NOTES}


def test_round_options_are_candidates_plus_none():
    runner = Runner(reply(NONE_ROUTE))
    select_notes("q", ["on_bound", "nature_check"], "fr", runner)
    spec = runner.calls[0][0]
    assert [r.name for r in spec.routes] == ["on_bound", "nature_check", NONE_ROUTE]
    assert [r.description for r in spec.routes[:2]] == [BY_ID["on_bound"].description_fr,
                                                          BY_ID["nature_check"].description_fr]
    assert all(r.reply and not r.tools for r in spec.routes)


def test_route_outside_candidates_ignored():
    sel = select_notes("q", ["on_bound"], "fr", Runner(reply("fictitious")))
    assert sel.ids == [] and sel.status == "none"


def test_at_most_two_notes():
    runner = Runner(reply("on_bound"), reply("nature_check"), reply("fictitious"))
    sel = select_notes("q", ["on_bound", "nature_check", "fictitious"], "fr", runner)
    assert sel.ids == ["on_bound", "nature_check"] and sel.status == "selected"
    assert len(runner.calls) == MAX_NOTES == 2
    assert [r.name for r in runner.calls[1][0].routes] == ["nature_check", "fictitious", NONE_ROUTE]


def test_aucune_stops():
    runner = Runner(reply("on_bound"), reply(NONE_ROUTE), reply("nature_check"))
    sel = select_notes("q", ["on_bound", "nature_check", "fictitious"], "fr", runner)
    assert sel.ids == ["on_bound"] and len(runner.calls) == 2
    assert select_notes("q", ["on_bound"], "fr", Runner(reply(NONE_ROUTE))).status == "none"


def test_no_candidate_no_run():
    runner = Runner()
    sel = select_notes("q", [], "fr", runner)
    assert sel.status == "not_requested" and sel.ids == [] and runner.calls == []


@pytest.mark.parametrize("item", [reply(None, outcome="unavailable"), reply("on_bound", outcome="answered"),
                                  RuntimeError("down")])
def test_unavailable_gives_facts_alone(item):
    sel = select_notes("q", ["on_bound"], "fr", Runner(item))
    assert sel.status == "unavailable" and sel.ids == []


def test_unavailable_after_a_selection_keeps_it():
    sel = select_notes("q", ["on_bound", "nature_check"], "fr", Runner(reply("on_bound"), RuntimeError("down")))
    assert sel.ids == ["on_bound"] and sel.status == "selected"


def test_runs_at_confidential():
    runner = Runner(reply("on_bound"), reply(NONE_ROUTE))
    select_notes("q", ["on_bound", "nature_check"], "ar", runner)
    for spec, request in runner.calls:
        assert request.level == "confidential" and request.language == "ar"
        assert spec.tools == []
        assert (spec.route_task, spec.bind_task, spec.draft_task) == notes.TASKS


def test_every_note_has_label_and_both_languages():
    assert len({n.id for n in NOTES}) == len(NOTES) == 10
    for n in NOTES:
        assert n.label in ("legal", "contractual", "internal", "recommendation")
        assert n.text["fr"].strip() and n.text["ar"].strip()
        assert any(ord(ch) in ARABIC for ch in n.text["ar"])
        assert n.description_fr.strip()
    assert len({n.description_fr for n in NOTES}) == len(NOTES)


def test_note_texts_have_no_digit():
    pieces = [n.description_fr for n in NOTES] + [t for n in NOTES for t in n.text.values()]
    pieces += [notes.NONE_DESCRIPTION, notes.SYSTEM_PROMPT, *notes.NONE_TEXT.values()]
    for piece in pieces:
        assert not any(unicodedata.category(ch) == "Nd" or ch.isdigit() for ch in piece), piece


def test_build_round_spec_valid():
    for lang in ("fr", "ar"):
        for size in (1, 2, 5, 10):
            assert len(build_round_spec(ALL_IDS[:size], lang).routes) == size + 1
        for pair in itertools.combinations(ALL_IDS, 2):
            build_round_spec(list(pair), lang)
        build_round_spec(ALL_IDS, lang)


def test_candidates_follow_context():
    assert candidates(NoteContext()) == []
    S = frozenset
    cases = [
        (NoteContext(flags=S({"to_confirm"})), "confirm_rules"),
        (NoteContext(flags=S({"inactive"})), "confirm_rules"),
        (NoteContext(boundary=True), "on_bound"),
        (NoteContext(sections=S({"procedure"})), ["estimate_basis", "nature_check"]),
        (NoteContext(committee_undetermined=True), "committee_open"),
        (NoteContext(fictitious_corpus=True), "fictitious"),
        (NoteContext(sections=S({"article"})), "read_whole_article"),
        (NoteContext(sections=S({"search"})), ["read_whole_article", "search_partial"]),
        (NoteContext(sections=S({"tender"})), "watch_validity"),
        (NoteContext(risk_shown=True), "risk_simulated"),
    ]
    for ctx, expected in cases:
        assert candidates(ctx) == ([expected] if isinstance(expected, str) else expected)
    assert candidates(NoteContext(flags=S({"simulated"}))) == []


def test_agent_reply_text_is_never_read():
    tree = ast.parse(Path(notes.__file__).read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    seen = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "reply" and isinstance(node.ctx, ast.Load):
            parent = parents[node]
            assert isinstance(parent, ast.Attribute) and parent.attr in {"outcome", "route"}, ast.dump(parent)
            seen += 1
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"getattr", "vars"}
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"model_dump", "model_dump_json", "__dict__"}
    assert seen >= 2
