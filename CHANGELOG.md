# Changelog

All notable changes to lunar are documented here. The format follows
Keep a Changelog; versions are semantic.

## [0.2.0] — 2026-12-31

### Added
- **OBS Browser-Source Overlay (`/overlay`)**: transparent, zero-chrome
  live waveform + real-time caption overlay driven by WebSocket
  `subscribe` (`role: "overlay"`) events (`rms`, `duration_ms`, `text`).
  Supports query parameters `pos`, `align`, `bars`, `accent`, and `caption`.
- **Voice Blending**: mix primary voice with a secondary voice style
  using a configurable ratio (`voice_blend_enabled`, `voice_blend_b`,
  `voice_blend_ratio`).
- **Preset EQ & Soft-Knee DSP (`app/dsp.py`)**: pure-NumPy frequency-domain
  biquad EQ presets (`flat`, `broadcast`, `warm`, `crisp`, `radio`, `night`)
  plus soft-knee limiting, exposed via `/api/eq-presets`.
- **Quick-Phrase Soundboard**: customizable stream phrase chips in the
  live console with `Alt+1..8` hotkeys and an editor in the config console.
- **Tests**: 67 stub-mode tests passing (including `test_dsp.py`, config
  sanitization for v0.2 fields, and live WebSocket overlay event delivery).

## [0.1.0] — 2026-11-05

### Added
- One-click launchers: `run.sh` (Linux/macOS) and `run.bat` (Windows) —
  private venv, pinned deps, first-run model download, browser open.
- Realtime speech pipeline: type → Enter → sentence-streamed audio over
  WebSocket, first words playing while the rest synthesizes.
- Minimalist live console: giant input, Enter/Esc/Shift+Enter, live
  first-word latency readout, speaking waveform, clickable history.
- Deep config console (live-saved, broadcast to every open console):
  - voice tab: searchable 41-voice grid with auditions, speech language
    (Indonesian default), speed, sentence/clause pauses
  - behavior tab: Enter vs Ctrl+Enter, streaming, fast-first-chunk,
    chunk length, inter-chunk gap
  - pronunciation tab: live dictionary editor with test-speak and
    JSON import/export
  - appearance tab: dark/light, font size, latency readout, history, gain
  - engine tab: fp32/int8 variant with hot reload, ORT threads, warmup,
    file status, in-app downloader, session stats, config export/import/reset
- Per-line inline overrides: `/en`, `/id`, `/v <voice>`, `/s <speed>`.
- Multi-line paste: each line queued and spoken in order.
- In-app model downloader with progress (REST + UI banner).
- Stub mode (`LUNAR_STUB=1`) for model-free UI work and CI.
- Offline modelpack builder (`tools/offline_pack.py`), latency benchmark
  (`tools/bench.py`), WS protocol e2e checker (`tools/e2e_check.py`).
- Test suite: 56 stub-mode tests (unit + full WS protocol e2e) plus a
  real-model suite gated behind `LUNAR_LIVE=1`.
- GitHub Actions CI: pytest matrix (3.12/3.13) + smoke boot of the
  real server with health/HTML checks + launcher path verification.
- Docs: English README + Indonesian README, NOTICE with full model
  attribution, MIT license.
