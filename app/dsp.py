"""Pure-NumPy audio DSP: preset EQ filters and soft-knee limiting.

Uses frequency-domain biquad transfer functions over ``np.fft.rfft`` so
filtering runs in O(N log N) without Python sample loops or SciPy.
"""
from __future__ import annotations

import math
import numpy as np

EQ_PRESETS: dict[str, str] = {
    "flat": "Flat (no EQ)",
    "broadcast": "Broadcast (clarity + presence)",
    "warm": "Warm (cozy low-end)",
    "crisp": "Crisp (airy articulation)",
    "radio": "Radio (bandpass comms)",
    "night": "Night (soft & compressed)",
}


def _biquad_mag(freqs: np.ndarray, sr: int, kind: str, f0: float,
                gain_db: float = 0.0, q: float = 0.707) -> np.ndarray:
    """Return complex frequency response H(e^{jw}) for a standard Audio EQ Cookbook biquad."""
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * q)
    a = 10.0 ** (gain_db / 40.0)

    if kind == "highpass":
        b0 = (1.0 + cos_w0) / 2.0
        b1 = -(1.0 + cos_w0)
        b2 = (1.0 + cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif kind == "lowpass":
        b0 = (1.0 - cos_w0) / 2.0
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif kind == "lowshelf":
        sq = 2.0 * math.sqrt(a) * alpha
        b0 = a * ((a + 1.0) - (a - 1.0) * cos_w0 + sq)
        b1 = 2.0 * a * ((a - 1.0) - (a + 1.0) * cos_w0)
        b2 = a * ((a + 1.0) - (a - 1.0) * cos_w0 - sq)
        a0 = (a + 1.0) + (a - 1.0) * cos_w0 + sq
        a1 = -2.0 * ((a - 1.0) + (a + 1.0) * cos_w0)
        a2 = (a + 1.0) + (a - 1.0) * cos_w0 - sq
    elif kind == "highshelf":
        sq = 2.0 * math.sqrt(a) * alpha
        b0 = a * ((a + 1.0) + (a - 1.0) * cos_w0 + sq)
        b1 = -2.0 * a * ((a - 1.0) + (a + 1.0) * cos_w0)
        b2 = a * ((a + 1.0) + (a - 1.0) * cos_w0 - sq)
        a0 = (a + 1.0) - (a - 1.0) * cos_w0 + sq
        a1 = 2.0 * ((a - 1.0) - (a + 1.0) * cos_w0)
        a2 = (a + 1.0) - (a - 1.0) * cos_w0 - sq
    elif kind == "peaking":
        b0 = 1.0 + alpha * a
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * a
        a0 = 1.0 + alpha / a
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / a
    else:
        return np.ones_like(freqs, dtype=np.complex128)

    w = 2.0 * math.pi * freqs / sr
    z1 = np.exp(-1j * w)
    z2 = z1 * z1
    num = b0 + b1 * z1 + b2 * z2
    den = a0 + a1 * z1 + a2 * z2
    return num / np.where(np.abs(den) < 1e-12, 1e-12, den)


def _soft_compress(audio: np.ndarray, drive: float = 1.25, ceiling: float = 0.96) -> np.ndarray:
    """Gentle tanh soft-knee compression + peak ceiling."""
    if drive <= 0:
        return audio
    out = np.tanh(audio * drive) / math.tanh(drive)
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > ceiling:
        out = out * (ceiling / peak)
    return out.astype(np.float32)


def apply_eq(audio: np.ndarray, sr: int, preset: str) -> np.ndarray:
    """Apply a named EQ preset to mono float32 audio. Returns float32 in [-1, 1]."""
    a = np.asarray(audio, dtype=np.float32)
    if a.size == 0 or preset == "flat" or preset not in EQ_PRESETS:
        return a

    n = a.size
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    h = np.ones_like(freqs, dtype=np.complex128)

    if preset == "broadcast":
        h *= _biquad_mag(freqs, sr, "highpass", 85.0, q=0.707)
        h *= _biquad_mag(freqs, sr, "peaking", 3200.0, gain_db=3.2, q=1.1)
        h *= _biquad_mag(freqs, sr, "lowshelf", 180.0, gain_db=1.5, q=0.707)
    elif preset == "warm":
        h *= _biquad_mag(freqs, sr, "lowshelf", 220.0, gain_db=3.8, q=0.707)
        h *= _biquad_mag(freqs, sr, "highshelf", 5500.0, gain_db=-2.5, q=0.707)
    elif preset == "crisp":
        h *= _biquad_mag(freqs, sr, "highpass", 100.0, q=0.707)
        h *= _biquad_mag(freqs, sr, "highshelf", 4200.0, gain_db=4.0, q=0.707)
    elif preset == "radio":
        h *= _biquad_mag(freqs, sr, "highpass", 320.0, q=0.9)
        h *= _biquad_mag(freqs, sr, "lowpass", 3400.0, q=0.9)
        h *= _biquad_mag(freqs, sr, "peaking", 1400.0, gain_db=3.5, q=1.2)
    elif preset == "night":
        h *= _biquad_mag(freqs, sr, "highpass", 70.0, q=0.707)
        h *= _biquad_mag(freqs, sr, "peaking", 3500.0, gain_db=-2.5, q=1.0)

    filtered = np.fft.irfft(np.fft.rfft(a) * h, n=n).astype(np.float32)

    if preset == "broadcast":
        filtered = _soft_compress(filtered, drive=1.35, ceiling=0.95)
    elif preset == "radio":
        filtered = _soft_compress(filtered, drive=1.9, ceiling=0.92)
    elif preset == "night":
        filtered = _soft_compress(filtered, drive=1.6, ceiling=0.88)
    else:
        filtered = np.clip(filtered, -1.0, 1.0).astype(np.float32)

    return filtered


def chunk_rms(audio: np.ndarray) -> float:
    """Normalized RMS level [0.0, 1.0] for OBS overlay / metering."""
    if audio.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float32))))
    return round(min(1.0, rms * 2.5), 4)
