"""Banc d'essai des modèles de décision : requêtes de production, empreintes, étiquette « simulé » (#24)."""
import json
from datetime import UTC, datetime

import pytest

from app.evaluation import decide_benchmark as bench
from app.evaluation.loader import SetValidationError, load_set
from app.evaluation.models import DecideItem
from modules.inference import contract as inference

NOW = lambda: datetime(2026, 11, 29, 12, 0, tzinfo=UTC)  # noqa: E731


def _decision(request, model, choice, p=0.9):
    options = list(request.options)
    rest = (1 - p) / (len(options) - 1)
    return inference.Decision(
        task=request.task, choice=choice, probabilities={o: (p if o == choice else rest) for o in options},
        usage=inference.CallUsage(provider="fake", model=model, latency_ms=0, trace_id="t"))


def _always_right(task):
    """A stand-in that knows the right choice of each item: it looks the request up among the built ones."""
    answers = {}
    for item in bench.load_items(task).items:
        request, expected = task.build(item)
        answers[inference.request_fingerprint(request)] = expected
    return lambda request, model: _decision(request, model, answers[inference.request_fingerprint(request)])


@pytest.fixture(scope="module", params=sorted(bench.TASKS))
def task(request):
    return bench.TASKS[request.param]


def test_committed_sets_load_and_are_public_or_internal(task):
    eval_set = bench.load_items(task)
    assert len(eval_set.items) >= 16 and eval_set.synthetic
    assert {i.level for i in eval_set.items} <= {"public", "internal"}


def test_uses_production_builder_request():
    # language: the request equals the one the production consult sends for the same text and options
    item = bench.load_items(bench.TASKS["language.detect"]).items[0]
    request, expected = bench.TASKS["language.detect"].build(item)
    from modules.language.contract import build_decide_request
    assert request == build_decide_request(item.text, list(item.options), level=item.level)
    assert expected == item.expected and expected in request.options
    # dalila: the expected choice is an option the production builder wrote, the closed list ends with NONE
    item = bench.load_items(bench.TASKS["dalila.concept_decide"]).items[0]
    request, expected = bench.TASKS["dalila.concept_decide"].build(item)
    assert expected in request.options and request.options[-1] == "aucun de ces concepts"
    # briefing: the options are the production route descriptions and the label is the production one
    item = bench.load_items(bench.TASKS["proc.briefing_route"]).items[0]
    request, expected = bench.TASKS["proc.briefing_route"].build(item)
    assert expected in request.options and [m.level for m in request.messages] == ["public", "confidential"]


def test_every_item_of_every_set_builds(task):
    for item in bench.load_items(task).items:
        request, expected = task.build(item)
        assert expected in request.options and request.task == task.task


def test_offline_run_labelled_simulated(task, tmp_path, capsys):
    code = bench.main(["--task", task.task, "--model", "ollama.chat", "--out", str(tmp_path)])
    assert code == 0 and "simulé" in capsys.readouterr().out
    (path,) = tmp_path.glob("*.json")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["basis"] == "simulated"
    assert report["registry_block"] is None or report["registry_block"]["basis"] == "simulated"
    assert report["registry_block"] is None or report["registry_block"]["report"].startswith("simulated:")


def test_live_is_refused_for_the_test_provider(tmp_path, monkeypatch):
    spec = inference.ModelSpec(id="t.fake", provider="fake", name="t", clearance="internal", operations=["decide"])
    monkeypatch.setattr(inference, "list_models", lambda: [spec])
    assert bench.main(["--task", "language.detect", "--model", "t.fake", "--out", str(tmp_path), "--live"]) == 2
    assert list(tmp_path.glob("*.json")) == []


def test_unknown_model_is_refused(tmp_path):
    assert bench.main(["--task", "language.detect", "--model", "ghost", "--out", str(tmp_path)]) == 2


def test_report_carries_fingerprints(task):
    report = bench.run_benchmark(task, bench.load_items(task), "ollama.chat", decide=_always_right(task),
                                 live=False, now=NOW)
    assert report["model_fingerprint"] == inference.model_fingerprint("ollama.chat")
    assert report["request_fingerprint"] == inference.request_fingerprint(task.probe())
    assert report["basis"] == "simulated" and report["answered"] == report["items"] and report["errors"] == {}
    assert report["report_id"].startswith(f"{task.task}.ollama.chat.20261129T120000Z.")
    block = report["registry_block"]  # every answer right at 0.9: the smallest value is 0.9 over all items
    assert (block["value"], block["accepted"], block["basis"]) == (0.9, report["items"], "simulated")
    assert block["report"] == "simulated:" + report["report_id"]
    inference.DecisionThreshold(**block)  # the block is a valid registry block


def test_wrong_answers_below_target_give_no_threshold(task):
    def always_first(request, model):
        return _decision(request, model, request.options[0])

    report = bench.run_benchmark(task, bench.load_items(task), "ollama.chat", decide=always_first, live=False)
    assert report["derived"] is None and report["registry_block"] is None


def test_item_errors_are_counted_by_class_and_never_by_message(task):
    def broken(request, model):
        raise inference.NoModelAvailable("SECRET-TEXT")

    report = bench.run_benchmark(task, bench.load_items(task), "ollama.chat", decide=broken, live=False)
    assert report["errors"] == {"NoModelAvailable": report["items"]} and report["answered"] == 0
    assert "SECRET-TEXT" not in json.dumps(report)


def test_answer_from_another_model_is_not_counted(task):
    report = bench.run_benchmark(task, bench.load_items(task), "ollama.chat", live=False,
                                 decide=lambda request, model: _decision(request, "lunaroute.chat", request.options[0]))
    assert report["answered"] == 0 and report["errors"] == {"BenchmarkRefused": report["items"]}


def test_refuses_confidential_items(tmp_path):
    set_file = tmp_path / "language_detect.yaml"
    set_file.write_text(
        "format: afi-eval/1\nset_id: dalila.decide.language_detect\nversion: 1.0.0\nproduct: dalila\ntask: decide\n"
        "status: active\nsynthetic: true\ndescription: x\nitems:\n- id: a.01\n  text: bonjour\n"
        "  level: confidential\n  options: [en, fr]\n  expected: fr\n", encoding="utf-8")
    with pytest.raises(SetValidationError, match="level"):
        load_set(set_file, languages=(), world={}, root=tmp_path)
    with pytest.raises(Exception):
        DecideItem(id="a.01", text="x", level=None, options=["a", "b"], expected="a")


def test_a_personal_datum_in_an_item_is_refused(tmp_path):
    set_file = tmp_path / "language_detect.yaml"
    set_file.write_text(
        "format: afi-eval/1\nset_id: dalila.decide.language_detect\nversion: 1.0.0\nproduct: dalila\ntask: decide\n"
        "status: active\nsynthetic: true\ndescription: x\nitems:\n- id: a.01\n  text: appelez le +21612345678\n"
        "  level: public\n  options: [en, fr]\n  expected: fr\n", encoding="utf-8")
    with pytest.raises(SetValidationError, match="téléphone"):
        load_set(set_file, languages=(), world={}, root=tmp_path)


def test_live_synthetic_set_is_refused_before_any_model_call():
    task = bench.TASKS["language.detect"]
    calls = []
    with pytest.raises(bench.BenchmarkRefused, match="synthétique"):
        bench.run_benchmark(task, bench.load_items(task), "ollama.chat", live=True,
                            decide=lambda request, model: calls.append(request))
    assert calls == []
