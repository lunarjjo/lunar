# Changelog

All notable changes to lunar are documented here. The format follows
Keep a Changelog; versions are semantic.

## [0.4.1] — 2026-12-31

### Fixed
- **Clip replay during speech**: `POST /api/clips/<id>/play` now cancels every
  in-flight speak job on the server before streaming the clip. Previously the
  console stopped its local audio, but the old job kept synthesizing and its
  remaining chunks arrived and played after the clip. Jobs are tracked in a
  per-server runner registry; a cancelled job is not added to the clip archive.
- **Test**: slow-engine regression test proving `stopped` arrives before `clip`
  and the only audio after cancellation is the saved clip WAV (107 tests).

## [0.4.0] — 2026-12-31

### Added
- **Clip archive (`app/clips.py`)**: every completed spoken line is saved as a
  WAV file in `clips/` (gitignored) with a JSON sidecar (text, voice, language,
  speed, duration, bytes, RMS, timestamp). Newest `max_clips` (1–200, default
  30) are kept; stopped/interrupted jobs and disabled `save_clips` write
  nothing.
- **Clip API**: `GET /api/clips` (newest first), `GET /api/clips/<id>.wav`
  (download/inline WAV for OBS), `POST /api/clips/<id>/play` (streams the exact
  saved audio back to every live console — no resynthesis — plus an overlay
  caption for the clip duration), `DELETE /api/clips/<id>`.
- **Live console + overlay**: `clip` event plays archived audio immediately
  (`stopAudio` then the stored WAV); the OBS overlay shows the clip caption and
  hides after the known duration.
- **Config console automation tab**: `save spoken lines as clips` switch,
  `clips to keep` input, and a clip archive table with play / wav / delete
  buttons that refreshes when a line ends.
- **Tests**: `test_clips.py` (store layout, traversal safety, pruning, corrupt
  sidecars) + REST/WS tests for save/disable/prune/replay/delete/stopped jobs.

## [0.3.0] — 2026-12-31

### Added
- **Remote control HTTP API**: `POST /api/say` (`text`, optional `mode`:
  `replace` | `queue`), `POST /api/phrase/<label>` (speak a quick-phrase by
  label, case-insensitive) and `POST /api/stop`. Every connected live console
  receives `remote_speak` / `remote_stop` over WebSocket — trigger lines from
  Stream Deck, OBS or scripts. Localhost only, like the rest of the server.
- **Scheduled announcements**: repeatable timed lines (1–1440 minutes) spoken
  automatically while a live console is connected. Pure scheduler in
  `app/automation.py` with an injectable clock; the timer arms on first sight
  and missed slots never burst into a backlog.
- **Persona presets**: save the current voice, blend, EQ, language, speed and
  pauses under a name and apply them in one click — `GET /api/presets`,
  `POST /api/presets/<name>`, `POST /api/presets/<name>/apply`,
  `DELETE /api/presets/<name>`.
- **Config console "automation" tab**: preset list with apply/delete, an
  announcement editor (enable, label, text, interval) and an API cheatsheet.
- **Tests**: announcement scheduler unit tests, config sanitization tests for
  both new fields, and REST/WS tests for say/phrase/stop/presets (92 passing).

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
