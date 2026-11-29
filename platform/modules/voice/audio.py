"""voice audio helpers: PCM/WAV conversion and the utterance segmenter.

PCM is signed 16-bit little-endian mono. numpy and the standard library only; nothing is written to disk.
"""
import io
import wave

import numpy as np

# Rates the speech provider's documented shapes accept (to_confirm). No resampling.
SPEECH_RATES = frozenset({8000, 16000})
# Rates a WAV may declare when it is read back.
WAV_READ_RATES = frozenset({8000, 16000, 24000, 48000})
SAMPLE_WIDTH = 2  # bytes per sample


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    """Wrap mono 16-bit PCM in an in-memory WAV whose header carries sample_rate."""
    if len(pcm) % SAMPLE_WIDTH:
        raise ValueError("pcm length must be even (16-bit samples)")
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(SAMPLE_WIDTH)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm)
    return buffer.getvalue()


def wav_to_pcm(data: bytes) -> tuple[bytes, int]:
    """Read a RIFF WAV that is mono, 16-bit, at a rate in WAV_READ_RATES. Raises ValueError otherwise."""
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            rate = reader.getframerate()
            if channels != 1:
                raise ValueError("wav must be mono")
            if width != SAMPLE_WIDTH:
                raise ValueError("wav must be 16-bit")
            if rate not in WAV_READ_RATES:
                raise ValueError("wav sample rate not supported")
            return reader.readframes(reader.getnframes()), rate
    except (wave.Error, EOFError) as error:
        raise ValueError("not a valid RIFF wav") from error


def duration_ms(pcm: bytes, sample_rate: int) -> int:
    """Duration of PCM in whole milliseconds (rounded down)."""
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    return (len(pcm) // SAMPLE_WIDTH) * 1000 // sample_rate


def utterance_refusal(pcm: bytes, sample_rate: int, max_utterance_s: float) -> str | None:
    """Why one utterance cannot be sent to speech to text, or None. The checks and their order are the engine's:
    a rate outside SPEECH_RATES or an odd length is `unsupported_audio`; more than `max_utterance_s` is `too_long`;
    zero whole milliseconds is `empty_audio`."""
    if sample_rate not in SPEECH_RATES or len(pcm) % SAMPLE_WIDTH:
        return "unsupported_audio"
    length_ms = duration_ms(pcm, sample_rate)
    if length_ms > max_utterance_s * 1000:
        return "too_long"
    if length_ms <= 0:
        return "empty_audio"
    return None


def split_frames(pcm: bytes, sample_rate: int, frame_ms: int = 20) -> list[bytes]:
    """Cut PCM into frame_ms frames; the last frame may be shorter."""
    if sample_rate <= 0 or frame_ms <= 0:
        raise ValueError("sample_rate and frame_ms must be positive")
    if len(pcm) % SAMPLE_WIDTH:
        raise ValueError("pcm length must be even (16-bit samples)")
    size = sample_rate * frame_ms // 1000 * SAMPLE_WIDTH
    if size <= 0:
        raise ValueError("frame too small")
    return [pcm[i : i + size] for i in range(0, len(pcm), size)]


class UtteranceSegmenter:
    """Energy-based cutter: push PCM, get back finished utterances (PCM bytes, trailing silence included)."""

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_ms: int = 20,
        energy_threshold: int = 500,
        min_speech_ms: int = 300,
        end_silence_ms: int = 700,
        max_utterance_ms: int = 30000,
    ) -> None:
        if sample_rate <= 0 or frame_ms <= 0 or (sample_rate * frame_ms) % 1000:
            raise ValueError("frame_ms must hold a whole number of samples")
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.energy_threshold = energy_threshold
        self.min_speech_ms = min_speech_ms
        self.end_silence_ms = end_silence_ms
        self.max_utterance_ms = max_utterance_ms
        self._frame_bytes = sample_rate * frame_ms // 1000 * SAMPLE_WIDTH
        self.reset()

    def reset(self) -> None:
        self._carry = b""
        self._frames: list[bytes] = []
        self._voiced = 0
        self._silence = 0

    def push(self, pcm: bytes) -> list[bytes]:
        if len(pcm) % SAMPLE_WIDTH:
            raise ValueError("pcm length must be even (16-bit samples)")
        data = self._carry + pcm
        usable = len(data) - len(data) % self._frame_bytes
        self._carry = data[usable:]
        out: list[bytes] = []
        for start in range(0, usable, self._frame_bytes):
            frame = data[start : start + self._frame_bytes]
            voiced = self._is_voiced(frame)
            if not self._frames and not voiced:
                continue  # leading silence is never buffered
            self._frames.append(frame)
            if voiced:
                self._voiced += 1
                self._silence = 0
            else:
                self._silence += 1
            ended = self._silence * self.frame_ms >= self.end_silence_ms
            capped = len(self._frames) * self.frame_ms >= self.max_utterance_ms
            if ended or capped:
                utterance = b"".join(self._frames)
                enough = self._voiced * self.frame_ms >= self.min_speech_ms
                self._frames, self._voiced, self._silence = [], 0, 0
                if enough or capped:
                    out.append(utterance)
        return out

    def _is_voiced(self, frame: bytes) -> bool:
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float64)
        return bool(np.sqrt(np.mean(samples * samples)) >= self.energy_threshold)
