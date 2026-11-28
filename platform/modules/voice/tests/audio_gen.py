"""Test audio generated in code: no audio file exists in the repository."""
import numpy as np


def tone(ms: int, freq: int = 300, amplitude: int = 8000, sample_rate: int = 16000) -> bytes:
    count = sample_rate * ms // 1000
    t = np.arange(count) / sample_rate
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype("<i2").tobytes()


def silence(ms: int, sample_rate: int = 16000) -> bytes:
    return bytes(sample_rate * ms // 1000 * 2)


def utterance(speech_ms: int = 600, trailing_silence_ms: int = 800, sample_rate: int = 16000) -> bytes:
    return tone(speech_ms, sample_rate=sample_rate) + silence(trailing_silence_ms, sample_rate)
