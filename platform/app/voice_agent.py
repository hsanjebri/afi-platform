"""Voice agent worker: `cd platform && python -m app.voice_agent start` (needs the `.[voice]` extra).

Starts the livekit-agents worker with the URL, key and secret taken from `VoiceSettings`, passed explicitly so
the worker never depends on what the ambient environment happens to hold. Nothing is logged or printed about
them: when one is missing only the variable names are printed.
"""
import sys

from app import voice_hands_free
from modules.voice import contract as voice
from modules.voice.settings import VoiceSettings, get_voice_settings

_EXTRA_MESSAGE = "the LiveKit SDK is not installed: install the `.[voice]` extra (pip install -e \".[voice]\")"


def _missing(settings: VoiceSettings) -> list[str]:
    names = []
    if not settings.livekit_url:
        names.append("LIVEKIT_URL")
    if settings.livekit_api_key is None or not settings.livekit_api_key.get_secret_value():
        names.append("LIVEKIT_API_KEY")
    if settings.livekit_api_secret is None or not settings.livekit_api_secret.get_secret_value():
        names.append("LIVEKIT_API_SECRET")
    return names


def main(settings: VoiceSettings | None = None) -> None:
    settings = settings or get_voice_settings()
    missing = _missing(settings)
    if missing:
        print("missing voice worker settings: " + ", ".join(missing), file=sys.stderr)
        raise SystemExit(2)
    try:
        from livekit.agents import WorkerOptions, cli
    except ImportError:
        print(_EXTRA_MESSAGE, file=sys.stderr)
        raise SystemExit(2) from None
    assert settings.livekit_api_key is not None and settings.livekit_api_secret is not None
    voice_hands_free.register()  # a `rassed-dg-` room is answered by the briefing agent; any other room is unchanged
    cli.run_app(WorkerOptions(  # parameter names are to_confirm
        entrypoint_fnc=voice.livekit_entrypoint,
        ws_url=settings.livekit_url,
        api_key=settings.livekit_api_key.get_secret_value(),
        api_secret=settings.livekit_api_secret.get_secret_value(),
    ))


if __name__ == "__main__":
    main()
