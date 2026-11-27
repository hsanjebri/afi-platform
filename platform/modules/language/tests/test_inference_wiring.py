"""The model paths through inference's real fake provider, in a subprocess.

The import rules forbid this package from importing inference internals, so a fresh process imports only
`modules.language.contract`; inference is configured by environment variables and a temporary registry file.
No network, no PostgreSQL, no Redis. The scripts print one JSON line made of statuses and flags, never a text.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[3]
TIMEOUT_S = 60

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
print(json.dumps(out))
"""


AMOUNT_REPLY = "Le lot TEST-A-07 est disponible, prix 1500 TND."
NEUTRAL_REPLY = "Le lot est disponible."


def _run(tmp_path: Path, model: str, level: str | None, reply: str = AMOUNT_REPLY) -> dict:
    registry = tmp_path / "registry.yaml"
    registry.write_text(_registry(model), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "REDIS_URL")}
    env.update({
        "PYTHONPATH": str(PLATFORM),
        "INFERENCE_ALLOW_FAKE": "true",
        "INFERENCE_REGISTRY_FILE": str(registry),
        "INFERENCE_CACHE_ENABLED": "false",
        "INFERENCE_METER": "memory",
    })
    script = f"LEVEL = {level!r}\nREPLY = {reply!r}\n" + _SCRIPT
    proc = subprocess.run([sys.executable, "-c", script], cwd=PLATFORM, env=env, capture_output=True,
                          text=True, timeout=TIMEOUT_S)
    assert proc.returncode == 0, proc.stderr[-500:]
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 1
    return json.loads(lines[0])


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
    # a provider without configuration fails the same way: flagged, never raised
    out = _run(tmp_path, "luna.chat", "internal", reply=NEUTRAL_REPLY)
    assert out["detect"]["status"] == "unavailable"
    assert out["rewrite"]["reason"] == "unavailable" and out["rewrite"]["original_kept"] is True


def test_amount_bound_for_an_external_model_is_blocked_before_the_provider(tmp_path):
    # luna.chat is not local, so guards scan what would be sent (#98): the amount is a finding and the call
    # is refused before the provider is reached, flagged as blocked, never raised, the original kept
    out = _run(tmp_path, "luna.chat", "internal", reply=AMOUNT_REPLY)
    assert out["rewrite"]["reason"] == "blocked" and out["rewrite"]["original_kept"] is True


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
