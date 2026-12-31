"""Tests for pure-NumPy EQ presets and RMS metering."""
import numpy as np

from app.dsp import EQ_PRESETS, apply_eq, chunk_rms

SR = 24000


def _sine(freq: float, dur: float = 0.25) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_all_presets_valid_range_and_dtype():
    sig = _sine(440.0) + 0.2 * _sine(3000.0)
    for preset in EQ_PRESETS:
        out = apply_eq(sig, SR, preset)
        assert out.dtype == np.float32
        assert out.shape == sig.shape
        assert float(np.max(np.abs(out))) <= 1.0


def test_flat_is_identity():
    sig = _sine(1000.0)
    out = apply_eq(sig, SR, "flat")
    assert np.allclose(out, sig)


def test_radio_attenuates_low_and_high_vs_mid():
    low = _sine(80.0)
    mid = _sine(1200.0)
    high = _sine(7500.0)
    e_low = float(np.mean(apply_eq(low, SR, "radio") ** 2))
    e_mid = float(np.mean(apply_eq(mid, SR, "radio") ** 2))
    e_high = float(np.mean(apply_eq(high, SR, "radio") ** 2))
    assert e_mid > e_low * 3.0
    assert e_mid > e_high * 3.0


def test_warm_boosts_low_relative_to_high():
    low = _sine(120.0)
    high = _sine(7000.0)
    e_low = float(np.mean(apply_eq(low, SR, "warm") ** 2))
    e_high = float(np.mean(apply_eq(high, SR, "warm") ** 2))
    assert e_low > e_high * 1.8


def test_empty_audio_safe():
    empty = np.array([], dtype=np.float32)
    assert apply_eq(empty, SR, "broadcast").size == 0
    assert chunk_rms(empty) == 0.0


def test_chunk_rms_bounds():
    assert chunk_rms(np.zeros(100, dtype=np.float32)) == 0.0
    loud = np.ones(100, dtype=np.float32)
    assert 0.0 < chunk_rms(loud) <= 1.0
