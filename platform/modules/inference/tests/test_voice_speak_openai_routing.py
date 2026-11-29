"""#241: with `voice.speak` routed to `openai.tts`, the voices chosen in the voice table are the ones OpenAI
receives, and the fallback is not the one answering. Test-local registry: the one on disk is not changed.
The voice table is read as data (`voices.yaml`), never imported across modules."""
import json
from pathlib import Path

import pytest
import yaml
from pydantic import SecretStr

from modules.inference.adapters.base import ProviderError
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.openai import OPENAI_VOICES, OpenAIAdapter
from modules.inference.contract import SpeakRequest, speak
from modules.inference.tests.fake_http_server import FakeHTTPServer, Respond
from modules.inference.tests.test_speech_service import (
    DERJA,
    RecordingAdapter,
    azure_down,
    derja_tts,
    silent_wav,
    speech_runtime,
)

TABLE = yaml.safe_load((Path(__file__).parents[2] / "voice" / "voices.yaml").read_text(encoding="utf-8"))
REPLIES = {"fr": "Bonjour, voici votre echeance.", "ar": "مرحبا، هذا موعدكم."}
MODELS = [
    {"id": "openai.tts", "provider": "openai", "name": "tts-name", "clearance": "internal",
     "operations": ["speak"], "enabled": True},
    {"id": "azure.tts", "provider": "azure", "name": "tts-name", "clearance": "internal",
     "operations": ["speak"], "enabled": True},
    {"id": "tapra.tts", "provider": "tapra", "name": "tapra-name", "clearance": "internal",
     "operations": ["speak"], "enabled": True},
]
TASKS = [{"task": "voice.speak", "operation": "speak", "priority": "live", "model": "openai.tts",
          "fallbacks": ["azure.tts", "tapra.tts"]}]


def _choice(product: str, language: str) -> dict:
    return TABLE["products"].get(product, {}).get(language) or TABLE["voices"][language]


def _request(product: str, language: str, text: str) -> SpeakRequest:
    choice = _choice(product, language)
    return SpeakRequest(task="voice.speak", text=text, language=choice["locale"], voice=choice["voice"],
                        provider_voices=choice.get("provider_voices", {}), level="internal")


def _spoken_by_openai(tmp_path, request):
    audio = silent_wav()
    azure = RecordingAdapter()
    with FakeHTTPServer(lambda r: Respond(200, [("Content-Type", "audio/wav")], audio)) as server:
        http = GuardedHttpClient(is_local=lambda host, addresses: True)
        openai = OpenAIAdapter(server.url + "/v1", http, SecretStr("sk-fake-test-key-0123456789"))
        with speech_runtime(tmp_path, models=MODELS, tasks=TASKS,
                            adapters={"openai": openai, "azure": azure, "tapra": RecordingAdapter()}) as world:
            result = speak(request)
            rows = world.rows()
    return result, audio, azure, server, rows


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("product", ["rassed", "dalila"])
def test_reply_spoken_by_openai_with_chosen_voice(tmp_path, language, product):
    expected = _choice(product, language)["provider_voices"]["openai"]
    result, audio, azure, server, rows = _spoken_by_openai(tmp_path, _request(product, language, REPLIES[language]))
    assert result.audio == audio
    assert (result.usage.provider, result.usage.model, result.usage.fallback_used) == ("openai", "openai.tts", False)
    assert [json.loads(r.body)["voice"] for r in server.requests] == [expected]
    assert expected in OPENAI_VOICES
    assert azure.calls == []                                    # no Azure attempt at all
    assert [(r.model, r.outcome) for r in rows] == [("openai.tts", "ok")]


def test_french_reply_spoken_by_openai_with_chosen_voice(tmp_path):
    result, _, azure, server, _ = _spoken_by_openai(tmp_path, _request("rassed", "fr", REPLIES["fr"]))
    assert result.usage.provider == "openai" and azure.calls == []
    assert json.loads(server.requests[0].body)["voice"] == TABLE["voices"]["fr"]["provider_voices"]["openai"]


def test_arabic_reply_spoken_by_openai_with_chosen_voice(tmp_path):
    result, _, azure, server, _ = _spoken_by_openai(tmp_path, _request("dalila", "ar", REPLIES["ar"]))
    assert result.usage.provider == "openai" and azure.calls == []
    assert json.loads(server.requests[0].body)["voice"] == TABLE["products"]["dalila"]["ar"]["provider_voices"]["openai"]


def test_azure_voice_name_still_refused_by_openai_adapter():
    adapter = OpenAIAdapter("http://unused/v1", GuardedHttpClient(is_local=lambda h, a: True),
                            SecretStr("sk-fake-test-key-0123456789"))
    with pytest.raises(ProviderError) as err:
        adapter.check_speak("fr-FR", "fr-FR-DeniseNeural")
    assert err.value.kind == "client"


def test_derja_still_falls_through_to_tapra(tmp_path):
    assert "openai" not in _choice("rassed", "aeb").get("provider_voices", {})
    tapra = RecordingAdapter()
    with FakeHTTPServer(lambda r: Respond(200, [("Content-Type", "audio/wav")], silent_wav())) as server:
        http = GuardedHttpClient(is_local=lambda host, addresses: True)
        openai = OpenAIAdapter(server.url + "/v1", http, SecretStr("sk-fake-test-key-0123456789"))
        with speech_runtime(tmp_path, models=MODELS, tasks=TASKS,
                            adapters={"openai": openai, "azure": azure_down(), "tapra": tapra}):
            result = speak(derja_tts(provider_voices=_choice("rassed", "aeb")["provider_voices"], text=DERJA))
    assert server.requests == []                                # OpenAI refused before any byte was sent
    assert (result.usage.provider, result.usage.fallback_used) == ("tapra", True)
