import builtins
import io
import pathlib
import struct
import wave

import pytest

from modules.voice import audio
from modules.voice.audio import SPEECH_RATES, UtteranceSegmenter, duration_ms, pcm_to_wav, split_frames, wav_to_pcm
from modules.voice.tests.audio_gen import silence, tone, utterance


def _wav(channels=1, width=2, rate=16000, frames=b"\x00\x00" * 160):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(frames)
    return buffer.getvalue()


@pytest.mark.parametrize("rate", [8000, 16000, 24000, 48000])
def test_wav_round_trip_keeps_rate(rate):
    pcm = tone(100, sample_rate=rate)
    data = pcm_to_wav(pcm, rate)
    assert data[:4] == b"RIFF"
    assert struct.unpack("<I", data[24:28])[0] == rate
    assert wav_to_pcm(data) == (pcm, rate)


def test_wav_to_pcm_rejects_stereo_8bit_bad_rate_and_non_riff():
    with pytest.raises(ValueError, match="mono"):
        wav_to_pcm(_wav(channels=2, frames=b"\x00\x00" * 320))
    with pytest.raises(ValueError, match="16-bit"):
        wav_to_pcm(_wav(width=1, frames=b"\x00" * 160))
    for rate in (7999, 8001, 11025, 44100):
        with pytest.raises(ValueError, match="rate"):
            wav_to_pcm(_wav(rate=rate))
    for rate in (8000, 16000, 24000, 48000):
        wav_to_pcm(_wav(rate=rate))
    for junk in (b"", b"not a wav at all", b"RIFF" + b"\x00" * 40):
        with pytest.raises(ValueError):
            wav_to_pcm(junk)


def test_speech_rates_are_8k_and_16k():
    assert SPEECH_RATES == frozenset({8000, 16000})
    assert 24000 not in SPEECH_RATES and 48000 not in SPEECH_RATES


def test_split_frames_lengths():
    pcm = tone(100)
    frames = split_frames(pcm, 16000)
    assert [len(f) for f in frames] == [640] * 5
    assert b"".join(frames) == pcm
    tail = split_frames(tone(110), 16000)
    assert [len(f) for f in tail] == [640] * 5 + [320]
    assert [len(f) for f in split_frames(tone(40, sample_rate=8000), 8000, frame_ms=10)] == [160] * 4
    assert split_frames(b"", 16000) == []
    with pytest.raises(ValueError):
        split_frames(b"\x00", 16000)
    assert duration_ms(tone(100), 16000) == 100
    assert duration_ms(b"", 16000) == 0


def test_segmenter_emits_one_utterance():
    seg = UtteranceSegmenter()
    assert seg.sample_rate == 16000
    pcm = utterance(600, 800)
    out = seg.push(pcm)
    assert len(out) == 1
    # speech plus the end silence run (700 ms), the rest of the silence is not part of it
    assert duration_ms(out[0], 16000) == 600 + 700
    assert out[0][: len(tone(600))] == tone(600)
    assert seg.push(silence(2000)) == []


def test_segmenter_min_speech_boundary():
    for speech_ms, expected in ((280, 0), (300, 1), (320, 1)):
        out = UtteranceSegmenter().push(utterance(speech_ms, 800))
        assert len(out) == expected, speech_ms


def test_segmenter_end_silence_boundary():
    for silence_ms, expected in ((680, 0), (700, 1), (720, 1)):
        out = UtteranceSegmenter().push(tone(600) + silence(silence_ms))
        assert len(out) == expected, silence_ms
    # a pause shorter than end_silence stays inside one utterance
    seg = UtteranceSegmenter()
    out = seg.push(tone(400) + silence(680) + tone(400) + silence(800))
    assert len(out) == 1 and duration_ms(out[0], 16000) == 400 + 680 + 400 + 700


def test_segmenter_cuts_at_max_utterance():
    for total_ms, expected in ((1980, 0), (2000, 1), (2020, 1)):
        out = UtteranceSegmenter(max_utterance_ms=2000).push(tone(total_ms))
        assert len(out) == expected, total_ms
    out = UtteranceSegmenter(max_utterance_ms=2000).push(tone(2000))
    assert duration_ms(out[0], 16000) == 2000
    assert len(UtteranceSegmenter(max_utterance_ms=2000).push(tone(4000))) == 2


def test_segmenter_energy_threshold_boundary():
    # constant amplitude gives RMS equal to that amplitude
    def level(amp):
        return (amp).to_bytes(2, "little", signed=True) * (320 * 40)

    assert len(UtteranceSegmenter(energy_threshold=500).push(level(500) + silence(800))) == 1
    assert UtteranceSegmenter(energy_threshold=500).push(level(499) + silence(800)) == []


def test_segmenter_ignores_leading_silence():
    seg = UtteranceSegmenter()
    out = seg.push(silence(5000) + utterance(600, 800))
    assert len(out) == 1
    assert duration_ms(out[0], 16000) == 1300
    assert out[0][:2] != b"" and out[0][: len(tone(20))] == tone(20)
    assert seg._frames == []


def test_segmenter_handles_partial_frames():
    pcm = utterance(600, 800)
    whole = UtteranceSegmenter().push(pcm)
    seg = UtteranceSegmenter()
    got = []
    for i in range(0, len(pcm), 98):
        got += seg.push(pcm[i : i + 98])
    assert got == whole
    with pytest.raises(ValueError):
        UtteranceSegmenter().push(b"\x00\x00\x00")
    with pytest.raises(ValueError):
        UtteranceSegmenter(sample_rate=16000, frame_ms=0)


def test_reset_drops_buffer():
    seg = UtteranceSegmenter()
    seg.push(tone(500) + b"\x01\x00")
    seg.reset()
    assert seg.push(silence(1500)) == []
    assert seg._carry == b"" and seg._frames == []


def test_no_file_opened(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("file opened")

    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(io, "open", refuse)
    monkeypatch.setattr(pathlib.Path, "open", refuse)
    data = pcm_to_wav(utterance(), 16000)
    pcm, rate = wav_to_pcm(data)
    assert len(UtteranceSegmenter(sample_rate=rate).push(pcm)) == 1
    assert audio.SAMPLE_WIDTH == 2


def test_no_audio_file_in_repository():
    root = pathlib.Path(__file__).resolve().parents[3]
    suffixes = {".wav", ".mp3", ".ogg", ".opus", ".flac", ".m4a", ".pcm", ".webm"}
    found = [p for p in (root / "modules" / "voice").rglob("*") if p.suffix.lower() in suffixes]
    assert found == []
