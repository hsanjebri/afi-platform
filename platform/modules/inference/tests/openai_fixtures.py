"""Fixtures for the end-to-end guarantee tests: a fake OpenAI-compatible server and real wiring.

`openai_handler(behaviours)` is a `FakeHTTPServer` handler. It answers chat completions, streams
and embeddings and picks the behaviour by the JSON `model` field of the request. A behaviour is a
string (`ok`, `reply:<text>`, `logprobs:<json>`, `wrong_dims`) or any behaviour object of
`fake_http_server` (`Respond`, `Hang`, `TrickleHeaders`, `Close`, `Sse`, ...). The key `"*"` is the
default. `build_runtime` wires real `OpenAICompatAdapter`s over a real `GuardedHttpClient` and the
fake servers, with short budgets, a made-up key and an in-memory meter. Fake values only.
"""
import json
import socket
from collections.abc import Mapping

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.anthropic import AnthropicAdapter
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.openai import OpenAIAdapter
from modules.inference.adapters.openai_compat import OpenAICompatAdapter
from modules.inference.locality import addresses_are_local
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import Runtime
from modules.inference.runtime import build_runtime as _build_runtime
from modules.inference.tests.fake_http_server import RecordedRequest, Respond, Sse
from modules.inference.tests.guards_double import MemoryGuards
from modules.inference.tests.helpers import http_model, write_registry

FAKE_KEY = "fake-key-for-tests-only"
VECTOR_VALUE = 0.13579
BUDGETS = {"connect_s": 0.3, "read_s": 0.3, "attempt_s": 0.6, "call_s": 1.5, "max_attempts": 1, "backoff_s": 0.01}


def _json(status: int, payload: dict, header: tuple[str, str] | None) -> Respond:
    headers = [("Content-Type", "application/json")]
    if header is not None:
        headers.append(header)
    return Respond(status=status, headers=tuple(headers), body=json.dumps(payload).encode())


def _option_count(request: RecordedRequest) -> int:
    """How many labelled options the last message lists (`[A] ...`, `[B] ...`)."""
    content = request.json["messages"][-1]["content"]
    return max(2, sum(1 for line in content.split("\n") if len(line) > 4 and line[0] == "[" and line[2:4] == "] " and line[1].isupper()))


def _logprob_block(top: dict[str, float]) -> dict:
    token = max(top, key=top.get)
    return {"content": [{"token": token, "logprob": top[token],
                         "top_logprobs": [{"token": t, "logprob": v} for t, v in top.items()]}]}


def _chat(request: RecordedRequest, text: str, top: dict[str, float] | None, header) -> Respond:
    choice: dict = {"message": {"role": "assistant", "content": text}}
    if top is not None and request.json.get("logprobs"):
        choice["logprobs"] = _logprob_block(top)
    return _json(200, {"choices": [choice], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}, header)


def _stream(text: str) -> Sse:
    half = max(1, len(text) // 2)
    events = [json.dumps({"choices": [{"delta": {"content": part}}]}) for part in (text[:half], text[half:]) if part]
    events.append(json.dumps({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}))
    return Sse(events=tuple(events))


def _embeddings(request: RecordedRequest, dims: int, header) -> Respond:
    texts = request.json["input"]
    data = [{"index": i, "embedding": [VECTOR_VALUE] * dims} for i in range(len(texts))]
    return _json(200, {"data": data, "usage": {"prompt_tokens": 3}}, header)


def openai_handler(behaviours: Mapping[str, object], *, reply_header: tuple[str, str] | None = None, dims: int = 4):
    """A handler for `FakeHTTPServer`; `behaviours` maps a provider-side model name to a behaviour."""

    def handle(request: RecordedRequest):
        body = request.json if isinstance(request.json, dict) else {}
        behaviour = behaviours.get(str(body.get("model")), behaviours.get("*", "ok"))
        if not isinstance(behaviour, str):
            return behaviour
        if request.path.endswith("/embeddings"):
            return _embeddings(request, dims + 1 if behaviour == "wrong_dims" else dims, reply_header)
        top: dict[str, float] | None
        if behaviour.startswith("logprobs:"):
            top, text = json.loads(behaviour[len("logprobs:"):]), "A"
        elif behaviour.startswith("reply:"):
            top, text = None, behaviour[len("reply:"):]
        else:  # "ok"
            if request.json.get("logprobs"):
                top, text = {"A": -0.1, "B": -2.5}, "A"
            elif body.get("stream"):
                top, text = None, "hello world"
            elif "Choose exactly one" in str(request.json["messages"][-1]["content"]):
                n = _option_count(request)
                weights = [n - i for i in range(n)]
                total = sum(weights)
                top = None
                text = json.dumps({chr(65 + i): w / total for i, w in enumerate(weights)})
            else:
                top, text = None, "ok-reply"
        if body.get("stream"):
            return _stream(text)
        return _chat(request, text, top, reply_header)

    return handle


def resolver_to(address: str):
    """A resolver that maps every name to `address` (a stand-in for DNS; no real lookup)."""

    def resolve(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    return resolve


def _url(server) -> str | None:
    if server is None or isinstance(server, str):
        return server
    return server.url


def build_runtime(registry_path, servers: Mapping[str, object], *, local_hosts: str = "", meter=None, cache=None,
                  resolver=None, budgets: Mapping[str, float] | None = None, api_key: str | None = FAKE_KEY,
                  guards=None, guards_timeout_s: float | None = None, real_adapters: bool = False) -> Runtime:
    """An isolated runtime: real adapters and client over `servers` (provider -> fake server or URL).
    `servers` may name `lunaroute`, `ollama`, `anthropic` and `openai`. With `real_adapters` the runtime builds
    its own adapters and client from the settings (the production path; `resolver` is then not used).

    The caller installs it with `use_runtime` and shuts it down with `shutdown`. With no `meter`, an
    `AsyncMeter` over a `MemorySink` (read through `runtime.meter._sink`) is used. `guards` defaults to the
    in-memory double, so no test here needs a database.
    """
    limits = {**BUDGETS, **(budgets or {})}
    timing = {f"{cls}_{name}": value for cls in ("live", "background") for name, value in limits.items()}
    lunaroute, ollama = _url(servers.get("lunaroute")), _url(servers.get("ollama"))
    anthropic, openai = _url(servers.get("anthropic")), _url(servers.get("openai"))
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=registry_path, lunaroute_base_url=lunaroute, lunaroute_api_key=api_key,
        ollama_base_url=ollama, anthropic_base_url=anthropic, anthropic_api_key=api_key,
        openai_base_url=openai, openai_api_key=api_key, local_hosts=local_hosts, allow_fake=False, meter="memory", cache_enabled=False,
        **timing, **({} if guards_timeout_s is None else {"guards_timeout_s": guards_timeout_s})))
    if meter is None:
        meter = AsyncMeter(MemorySink(), flush_interval_s=0.05)
    if real_adapters:
        return _build_runtime(settings, cache=cache, meter=meter,
                              guards=guards if guards is not None else MemoryGuards())
    names = settings.inference.local_host_names
    http = GuardedHttpClient(is_local=lambda host, addresses: addresses_are_local(host, addresses, names),
                             resolver=resolver or socket.getaddrinfo)
    adapters = {
        "lunaroute": OpenAICompatAdapter("lunaroute", lunaroute, http, api_key, require_key=True),
        "ollama": OpenAICompatAdapter("ollama", ollama, http, None, require_key=False),
        "anthropic": AnthropicAdapter("anthropic", anthropic, http, api_key, require_key=True),
        "openai": OpenAIAdapter(openai, http, api_key, require_key=True),
    }
    return _build_runtime(settings, adapters=adapters, cache=cache, meter=meter,
                          guards=guards if guards is not None else MemoryGuards())


def standard_models() -> list[dict]:
    return [
        http_model("lunaroute.chat", name="luna-chat"),
        http_model("lunaroute.chat2", name="luna-chat-2"),
        {"id": "lunaroute.embed", "provider": "lunaroute", "name": "luna-embed", "clearance": "internal",
         "operations": ["embed"], "dimensions": 4},
        http_model("anthropic.chat", provider="anthropic", name="claude-chat", decide_mode="verbalized"),
        http_model("openai.chat", provider="openai", name="openai-chat"),
        http_model("ollama.chat", provider="ollama", name="ollama-chat", clearance="confidential",
                   decide_mode="verbalized"),
        {"id": "ollama.embed", "provider": "ollama", "name": "ollama-embed", "clearance": "confidential",
         "operations": ["embed"], "dimensions": 4},
    ]


def standard_tasks(primary: str = "lunaroute.chat") -> list[dict]:
    def task(name, operation, model, fallbacks=(), priority="live"):
        return {"task": name, "operation": operation, "priority": priority, "model": model,
                "fallbacks": list(fallbacks)}

    return [
        task("proc.gen", "generate", primary, ["ollama.chat"]),
        task("proc.stream", "stream", primary, ["ollama.chat"]),
        task("proc.pick", "decide", primary, ["ollama.chat"]),
        task("proc.emb", "embed", "lunaroute.embed", ["ollama.embed"], "background"),
        task("proc.only_luna", "generate", primary),
        task("proc.stream_luna", "stream", primary),
        task("proc.pick_luna", "decide", primary),
        task("proc.emb_luna", "embed", "lunaroute.embed", priority="background"),
        task("proc.only_ollama", "generate", "ollama.chat"),
        task("proc.only_anthropic", "generate", "anthropic.chat"),
        task("proc.stream_anthropic", "stream", "anthropic.chat"),
        task("proc.only_openai", "generate", "openai.chat"),
    ]


def write_standard_registry(tmp_path, *, primary: str = "lunaroute.chat", name: str = "registry"):
    directory = tmp_path / name
    directory.mkdir(exist_ok=True)
    return write_registry(directory, standard_models(), standard_tasks(primary))
