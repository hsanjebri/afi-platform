"""The model paths through inference's real fake provider, in a subprocess.

The import rules forbid this package from importing inference internals, so a fresh process imports only
`modules.language.contract`; inference is configured by environment variables and a temporary registry file.
No network, no PostgreSQL, no Redis: the subprocess pins both URLs to addresses that fail at once without a
network (a missing Unix socket), blanks the provider settings, drops every libpq variable, and pins every numeric
inference setting; each script prints the values it actually loaded and `_run` asserts they equal the pins, so a
host port, a `.env` or an inherited variable cannot change an outcome. The scripts print one JSON line made of
statuses and flags, never a text.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from kernel.config import InferenceSettings

PLATFORM = Path(__file__).resolve().parents[3]
TIMEOUT_S = 60
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://afi@/afi?host=/nonexistent-afi-test/no-postgres"
UNREACHABLE_REDIS_URL = "unix:///nonexistent-afi-test/no-redis.sock"
_BREAKER_PIN = "600"  # the store breaker must not close between two calls of one script on a slow machine
# The first call of a process builds inference's runtime lazily, and that build counts against the language module's
# own budget. The scripts run with budgets far above any machine's speed, so a loaded or slow runner can never turn
# an expected status into "timeout". These tests assert statuses, never time.
_BUDGETS = (
    "from modules.language import inference_port as _port\n"
    "_port.DETECT_BUDGET_S = _port.REFINE_BUDGET_S = _port.REWRITE_BUDGET_S = 120.0\n")

_MODELS = """version: 1
models:
  - {id: fake.conf, provider: fake, name: fc, clearance: confidential, operations: [generate, decide], decide_mode: verbalized}
  - {id: fake.int, provider: fake, name: fi, clearance: internal, operations: [generate, decide], decide_mode: verbalized}
  - {id: fake.off, provider: fake, name: fo, clearance: confidential, operations: [generate, decide], decide_mode: verbalized, enabled: false}
  - {id: luna.chat, provider: lunaroute, name: x, clearance: internal, operations: [generate, decide], decide_mode: verbalized}
tasks:
"""


def _registry(model: str) -> str:
    return _MODELS + "".join(
        f"  - {{task: language.{name}, operation: {op}, priority: live, model: {model}}}\n"
        for name, op in (("detect", "decide"), ("rewrite_reply", "generate"), ("arabizi_refine", "generate")))


_TAIL = r"""
import os
from kernel.config import get_settings
_s = get_settings()
_i = _s.inference
out["effective"] = {
    "database_url": _s.database_url, "redis_url": _s.redis_url,
    "inference": {n: str(getattr(_i, n)) for n in PINNED_FIELDS},
    "lunaroute_base_url": _i.lunaroute_base_url, "ollama_base_url": _i.ollama_base_url,
    "lunaroute_api_key_none": _i.lunaroute_api_key is None,
    "pg_env": sorted(k for k in os.environ if k.startswith("PG")),
}
print(json.dumps(out))
"""

_SCRIPT = r"""
import json
from modules.language import contract as c

out = {}
d = c.detect("ok bon yes", level=LEVEL)
out["detect"] = {"low": d.low_confidence, "by": d.decided_by, "status": d.model_status,
                 "choice_set": d.model_choice is not None, "language_set": d.language is not None}
r = c.rewrite_reply(REPLY, "ar", "Arab", source_language="fr", source_script="Latn", level=LEVEL)
out["rewrite"] = {"rewritten": r.rewritten, "reason": r.reason, "original_kept": r.text == REPLY}
v = c.arabizi_to_arabic("chnowa el prix mta3 el lot", level=LEVEL, refine=True)
out["refine"] = {"refined": v.refined, "status": v.model_status, "converted": v.converted_words}
""" + _TAIL


AMOUNT_REPLY = "Le lot TEST-A-07 est disponible, prix 1500 TND."
NEUTRAL_REPLY = "Le lot est disponible."


def _budget_pins() -> dict[str, str]:
    """INFERENCE_<NAME> for every int or float field of the inference settings, at its declared default."""
    pins = {}
    for name, field in InferenceSettings.model_fields.items():
        if field.annotation in (int, float):
            pins[f"INFERENCE_{name.upper()}"] = _BREAKER_PIN if name == "guards_breaker_s" else str(field.default)
    return pins


def _pins(registry: Path) -> dict[str, str]:
    """Every setting the call path reads, by environment variable name."""
    return {
        **_budget_pins(),
        "INFERENCE_ALLOW_FAKE": "true",
        "INFERENCE_REGISTRY_FILE": str(registry),
        "INFERENCE_CACHE_ENABLED": "false",
        "INFERENCE_METER": "memory",
        "INFERENCE_LOCAL_HOSTS": "",
    }


def _run(tmp_path: Path, model: str, level: str | None, reply: str = AMOUNT_REPLY, script: str = _SCRIPT) -> dict:
    registry = tmp_path / "registry.yaml"
    registry.write_text(_registry(model), encoding="utf-8")
    dropped = ("DATABASE_URL", "REDIS_URL", "RASSED_DATABASE_URL", "RASSED_REDIS_URL")
    prefixes = ("INFERENCE_", "LUNAROUTE_", "OLLAMA_", "PG")
    env = {k: v for k, v in os.environ.items() if k not in dropped and not k.startswith(prefixes)}
    pins = _pins(registry)
    env.update(pins)
    env.update({
        "PYTHONPATH": str(PLATFORM),
        "DATABASE_URL": UNREACHABLE_DATABASE_URL,
        "REDIS_URL": UNREACHABLE_REDIS_URL,
        "LUNAROUTE_BASE_URL": "", "LUNAROUTE_API_KEY": "", "OLLAMA_BASE_URL": "",
        "EVENTS_TRANSPORT": "memory", "AUDIT_STORE": "memory",
    })
    pinned_fields = sorted(k.removeprefix("INFERENCE_").lower() for k in pins)
    prefix = _BUDGETS + f"LEVEL = {level!r}\nREPLY = {reply!r}\nPINNED_FIELDS = {pinned_fields!r}\n"
    proc = subprocess.run([sys.executable, "-c", prefix + script], cwd=PLATFORM, env=env, capture_output=True,
                          text=True, timeout=TIMEOUT_S)
    assert proc.returncode == 0, proc.stderr[-500:]
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    _assert_pinned(out.pop("effective"), pins)
    return out


def _assert_pinned(effective: dict, pins: dict[str, str]) -> None:
    """The child loaded exactly what was pinned: no `.env`, inherited variable or default won."""
    assert effective["database_url"] == UNREACHABLE_DATABASE_URL
    assert effective["redis_url"] == UNREACHABLE_REDIS_URL
    assert effective["lunaroute_base_url"] is None and effective["ollama_base_url"] is None
    assert effective["lunaroute_api_key_none"] is True
    assert effective["pg_env"] == []
    loaded = effective["inference"]
    assert set(loaded) == {k.removeprefix("INFERENCE_").lower() for k in pins}
    for key, pin in pins.items():
        value = loaded[key.removeprefix("INFERENCE_").lower()]
        if key in _budget_pins():
            assert float(value) == float(pin), key
        else:
            assert value.lower() == pin.lower(), key


def test_budget_pins_cover_every_numeric_inference_setting():
    pins = _budget_pins()
    names = [n for n, f in InferenceSettings.model_fields.items() if f.annotation in (int, float)]
    for prefix in ("live_", "background_", "guards_"):
        assert any(n.startswith(prefix) for n in names)
    assert set(pins) == {f"INFERENCE_{n.upper()}" for n in names}
    for name in names:
        expected = 600.0 if name == "guards_breaker_s" else float(InferenceSettings.model_fields[name].default)
        assert float(pins[f"INFERENCE_{name.upper()}"]) == expected


def test_unscripted_decide_through_fake_provider(tmp_path):
    out = _run(tmp_path, "fake.conf", None)["detect"]
    assert out["low"] is True
    assert out["status"] in ("used", "rejected", "overruled")  # the model was consulted
    assert out["by"] in ("code", "model")  # and the answer says which path decided
    assert out["choice_set"] is True
    assert out["language_set"] is True


def test_unscripted_generate_rewrite_rejected_original_kept(tmp_path):
    out = _run(tmp_path, "fake.conf", "internal")
    rewrite = out["rewrite"]
    # whatever the fake returns, the module accepts a valid rewrite or keeps the original, flagged
    assert rewrite["rewritten"] is False or rewrite["reason"] == "rewritten"
    if not rewrite["rewritten"]:
        assert rewrite["original_kept"] is True
        assert rewrite["reason"] not in ("unavailable", "blocked", "timeout", "busy")  # the model did answer
    assert out["refine"]["status"] in ("used", "rejected")
    assert out["refine"]["converted"] > 0


def test_disabled_model_gives_unavailable_not_exception(tmp_path):
    out = _run(tmp_path, "fake.off", "internal")
    assert out["detect"]["status"] == "unavailable"
    assert out["detect"]["by"] == "code"
    assert out["rewrite"]["reason"] == "unavailable" and out["rewrite"]["original_kept"] is True
    assert out["refine"] == {"refined": False, "status": "unavailable", "converted": out["refine"]["converted"]}
    # an external model whose egress entry cannot be written fails the same way: flagged, never raised
    out = _run(tmp_path, "luna.chat", "internal", reply=NEUTRAL_REPLY)
    assert out["detect"]["status"] == "unavailable"
    assert out["rewrite"]["reason"] == "unavailable" and out["rewrite"]["original_kept"] is True
    assert out["refine"]["status"] == "unavailable"


def test_amount_bound_for_an_external_model_is_blocked_before_the_provider(tmp_path):
    # luna.chat is not local, so guards scan what would be sent (#98): the amount is a finding and the call
    # is refused before the provider is reached, flagged as blocked, never raised, the original kept. The clean
    # detect before it has already failed on the egress store in the same process, and the scan still decides
    out = _run(tmp_path, "luna.chat", "internal", reply=AMOUNT_REPLY)
    assert out["rewrite"]["reason"] == "blocked" and out["rewrite"]["original_kept"] is True


_ORDER_SCRIPT = r"""
import json
from modules.language import contract as c

out = {}
d = c.detect("ok bon yes", level=LEVEL)
out["steps"] = [{"step": "detect", "reason": d.model_status}]
for name, reply in (("neutral", NEUTRAL), ("amount", AMOUNT), ("neutral_again", NEUTRAL)):
    r = c.rewrite_reply(reply, "ar", "Arab", source_language="fr", source_script="Latn", level=LEVEL)
    out["steps"].append({"step": name, "reason": r.reason, "original_kept": r.text == reply})
""" + _TAIL


def test_egress_store_failure_keeps_the_decision_order(tmp_path):
    # the egress store fails on every call; a scan finding must still be reported before the egress record,
    # also after an earlier call already failed on the store: gate, scan, egress record, provider, deadline
    script = f"NEUTRAL = {NEUTRAL_REPLY!r}\nAMOUNT = {AMOUNT_REPLY!r}\n" + _ORDER_SCRIPT
    steps = _run(tmp_path, "luna.chat", "internal", script=script)["steps"]
    assert [s["reason"] for s in steps] == ["unavailable", "unavailable", "blocked", "unavailable"]
    assert all(s["original_kept"] for s in steps[1:])


def test_internal_model_with_unlabelled_text_is_blocked(tmp_path):
    # no level means confidential; the only model is cleared to internal, so inference's gate refuses
    out = _run(tmp_path, "fake.int", None)
    assert out["detect"]["status"] == "blocked" and out["detect"]["by"] == "code"
    assert out["rewrite"]["reason"] == "blocked" and out["rewrite"]["original_kept"] is True
    assert out["refine"]["status"] == "blocked" and out["refine"]["refined"] is False
    # personal data is refused by every clearance
    out = _run(tmp_path, "fake.conf", "personal")
    assert out["detect"]["status"] == "blocked"
    assert out["rewrite"]["reason"] == "blocked" and out["rewrite"]["original_kept"] is True


def test_conversion_baseline_without_model(tmp_path):
    out = _run(tmp_path, "fake.off", "internal")["refine"]
    assert out["converted"] > 0 and out["refined"] is False


_EVALUATE_SCRIPT = r"""
import json
from modules.language import contract as c

out = {}
items = [c.LabelledText(text="mkdj qsdf wxcv rtyu", variety="fr"),
         c.LabelledText(text="wxcv rtyu mkdj qsdf", variety="fr")]
report = c.evaluate_detection(items, use_model=True, level=LEVEL)
out["counts"] = report.model_status_counts
out["policy"] = report.policy
""" + _TAIL


def test_unlabelled_level_is_blocked_and_counted(tmp_path):
    # no level means confidential and the only model is cleared to internal: both consults are refused by the
    # real gate, and the report says so instead of passing for a model measurement
    out = _run(tmp_path, "fake.int", None, script=_EVALUATE_SCRIPT)
    assert out["counts"] == {"blocked": 2}


def test_public_level_reaches_the_model(tmp_path):
    out = _run(tmp_path, "fake.int", "public", script=_EVALUATE_SCRIPT)
    assert out["counts"] and "blocked" not in out["counts"]
    assert set(out["counts"]) <= {"used", "rejected", "overruled", "not_trusted"}
    assert sum(out["counts"].values()) == 2
