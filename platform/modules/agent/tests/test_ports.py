import ast
import contextvars
from pathlib import Path

from modules.agent import ports
from modules.agent.isolation import run_isolated
from modules.agent.ports import InferenceModels
from modules.inference import contract as inference
from modules.inference.contract import DecideRequest, GenerateRequest, Message

from .fakes import make_usage

AGENT_DIR = Path(__file__).resolve().parents[1]
MODEL_CLIENTS = (
    "openai", "anthropic", "ollama", "litellm", "httpx", "requests", "aiohttp", "urllib3", "google.generativeai",
    "cohere", "mistralai", "langchain_openai", "langchain_anthropic", "langchain_community", "langchain_ollama",
    "langsmith",
)


def _imported_modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_agent_imports_no_model_client():
    sources = [p for p in AGENT_DIR.rglob("*.py") if "tests" not in p.parts and "migrations" not in p.parts]
    assert AGENT_DIR / "ports.py" in sources
    for path in sources:
        for name in _imported_modules(path):
            for client in MODEL_CLIENTS:
                assert name != client and not name.startswith(client + "."), f"{path.name} imports {name}"


def _generate_request():
    return GenerateRequest(task="agent.draft", messages=[Message(role="user", content="x", level="public")])


def _decide_request():
    return DecideRequest(task="agent.route", messages=[Message(role="user", content="x", level="public")],
                         options=["a", "b"], options_level="public")


def test_inference_models_calls_the_contract(monkeypatch):
    seen = []
    generated = inference.GenerateResult(task="agent.draft", text="ok", usage=make_usage())

    def fake_generate(request):
        seen.append(("generate", request))
        return generated

    def fake_decide(request):
        seen.append(("decide", request))
        return inference.Decision(task="agent.route", choice="a", probabilities={"a": 1.0, "b": 0.0},
                                  usage=make_usage())

    monkeypatch.setattr(inference, "generate", fake_generate)
    monkeypatch.setattr(inference, "decide", fake_decide)
    models = InferenceModels()
    g, d = _generate_request(), _decide_request()
    assert models.generate(g) is generated
    assert models.decide(d).choice == "a"
    assert seen[0] == ("generate", g) and seen[1] == ("decide", d)
    assert ports.InferenceModels is InferenceModels


def test_inference_call_sees_caller_context(monkeypatch):
    var = contextvars.ContextVar("caller_state", default="unset")
    observed = []

    def fake_generate(request):
        observed.append(var.get())
        return inference.GenerateResult(task="agent.draft", text="ok", usage=make_usage())

    monkeypatch.setattr(inference, "generate", fake_generate)
    var.set("request-scoped")
    models = InferenceModels()
    # the isolated context itself does not see the caller's variable...
    assert run_isolated(var.get) == "unset"
    # ...but the contract call made from inside it does
    run_isolated(models.generate, _generate_request())
    assert observed == ["request-scoped"]
