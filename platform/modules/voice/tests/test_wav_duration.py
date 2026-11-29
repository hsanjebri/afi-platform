"""WAV duration in the voice contract (#88): whole milliseconds, mono 16-bit only."""
import io
import wave

import pytest

from modules.voice import contract
from modules.voice.audio import pcm_to_wav


def wav(pcm: bytes, rate: int = 16000) -> bytes:
    return pcm_to_wav(pcm, rate)


def test_one_second_16k_is_1000_ms():
    assert contract.wav_duration_ms(wav(bytes(32000), 16000)) == 1000


def test_one_second_24k_is_1000_ms():
    assert contract.wav_duration_ms(wav(bytes(48000), 24000)) == 1000


def test_one_sample_short_of_a_ms_rounds_down():
    # 15 999 of 16 000 samples: 999.9375 ms, rounded down
    assert contract.wav_duration_ms(wav(bytes(31998), 16000)) == 999


def test_stereo_raises():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(bytes(32000))
    with pytest.raises(ValueError):
        contract.wav_duration_ms(buffer.getvalue())


def test_not_wav_raises():
    with pytest.raises(ValueError):
        contract.wav_duration_ms(b"not a riff wav")
