"""Contrôle réel manuel des voix derja Tapra (#197). Jamais collecté par pytest, jamais importé par un test.

Usage, depuis la racine du dépôt (TAPRA_API_KEY exportée dans l'environnement) :

    TAPRA_API_KEY=tapra_sk_live_… python platform/scripts/tapra_live_check.py

Il construit un runtime avec Azure éteint (région et clé vidées), prononce une phrase derja publique
sans montant, écrit le WAV dans /tmp, puis affiche le modèle qui a servi, l'usage du repli, le nombre
de traces d'égress et la ligne de métrique du coût. Sortie 2 sans clé Tapra, 1 si aucun modèle ne sert.
Aucune clé, aucun texte prononcé et aucune valeur d'en-tête ne sont affichés.
"""
import logging
import os
import sys
from pathlib import Path

from pydantic import SecretStr

from kernel.config import InferenceSettings, Settings
from modules.inference import contract as inference
from modules.inference.protection import ContractGuards
from modules.inference.runtime import build_runtime, shutdown, use_runtime

DERJA_SENTENCE = "Aslema, el bureau des marchés publics yjawebek fi wa9t echay."
OUTPUT = Path("/tmp/rassed-tapra-check.wav")


class CountingGuards(ContractGuards):
    """The production guards, plus the number of egress records written."""

    def __init__(self) -> None:
        self.records = 0

    def record(self, record):
        stored = super().record(record)
        self.records += 1
        return stored


class MetricCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "modules.inference.metrics":
            self.lines.append(record.getMessage())


def main() -> int:
    key = (os.environ.get("TAPRA_API_KEY") or "").strip()
    if not key:
        print("TAPRA_API_KEY absente : contrôle réel non lancé.")
        return 2
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, azure_speech_region=None, azure_speech_key=None, tapra_api_key=SecretStr(key),
        meter="memory", cache_enabled=False, allow_fake=False))
    guards = CountingGuards()
    capture = MetricCapture()
    logging.getLogger("modules.inference.metrics").addHandler(capture)
    rt = build_runtime(settings, guards=guards)
    try:
        with use_runtime(rt):
            speech = inference.speak(inference.SpeakRequest(
                task="voice.speak", text=DERJA_SENTENCE, language="ar-TN", voice="ar-TN-HediNeural",
                provider_voices={"tapra": "youssef"}, level="public"))
    except inference.NoModelAvailable as exc:
        print(f"aucun modèle n'a servi l'appel ({exc})")
        return 1
    finally:
        shutdown(rt)
        logging.getLogger("modules.inference.metrics").removeHandler(capture)
    OUTPUT.write_bytes(speech.audio)
    print(f"served_by={speech.usage.model} provider={speech.usage.provider} "
          f"fallback_used={speech.usage.fallback_used}")
    print(f"egress_records={guards.records}")
    for line in capture.lines:
        print(f"metric {line}")
    print(f"wav={OUTPUT} bytes={len(speech.audio)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
