"""Local server: static console UI, REST config, realtime speech over WebSocket.

Everything binds to 127.0.0.1 by default — lunar is a personal live-voice
console, not a public service.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, automation, clips, config, dsp, paths, voice_meta
from .downloader import BackgroundDownloader
from .engine import LunarEngine
from .textproc import Overrides
from .wav import wav_bytes

STATE: dict[str, Any] = {}
DOWNLOADER = BackgroundDownloader()


def create_app(stub: bool | None = None, engine: LunarEngine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(_announce_loop())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    app = FastAPI(title="lunar", version=__version__, docs_url=None, redoc_url=None,
                  lifespan=lifespan)

    STATE["config"] = config.load()
    STATE["scheduler"] = automation.AnnouncementScheduler()
    STATE["clips"] = clips.ClipStore(paths.CLIPS_DIR)
    STATE["runners"] = {}
    STATE["engine"] = engine or LunarEngine(
        stub=stub if stub is not None else os.environ.get("LUNAR_STUB") == "1"
    )
    STATE["clients"] = set()
    STATE["overlays"] = set()
    STATE["started"] = time.time()

    engine = STATE["engine"]
    cfg = STATE["config"]

    if not engine.stub and engine.model_present(cfg["engine_variant"]) and cfg["warmup_on_start"]:
        # Load + warm in a background thread so the server is up instantly.
        def _boot() -> None:
            try:
                engine.load(cfg["engine_variant"])
                engine.warmup()
                print(f"[lunar] engine ready ({cfg['engine_variant']}) in {engine.load_ms:.0f} ms")
            except Exception as exc:  # noqa: BLE001
                print(f"[lunar] engine load deferred: {exc}")

        import threading
        threading.Thread(target=_boot, name="lunar-engine-boot", daemon=True).start()

    # ------------------------------------------------------------------ REST --

    @app.get("/api/config")
    def get_config() -> dict:
        return STATE["config"]

    @app.post("/api/config")
    async def post_config(patch: dict) -> dict:
        if patch.get("reset") is True:
            clean = config.save({})
        else:
            merged = {**STATE["config"], **patch}
            clean = config.save(merged)
        old_variant = STATE["config"]["engine_variant"]
        old_threads = STATE["config"]["ort_threads"]
        STATE["config"] = clean
        await _broadcast({"type": "config", "config": clean})
        if clean["engine_variant"] != old_variant or clean["ort_threads"] != old_threads:
            os.environ["LUNAR_ORT_THREADS"] = str(clean["ort_threads"])
            asyncio.get_running_loop().create_task(_engine_reload(clean["engine_variant"]))
        return clean

    @app.get("/api/voices")
    def get_voices() -> dict:
        return {"voices": voice_meta.catalog()}

    @app.get("/api/langs")
    def get_langs() -> dict:
        return {"langs": config.SUPPORTED_LANGS}

    @app.get("/api/eq-presets")
    def get_eq_presets() -> dict:
        return {"presets": dsp.EQ_PRESETS}

    @app.get("/api/status")
    def get_status() -> dict:
        return {
            "version": __version__,
            "uptime_s": round(time.time() - STATE["started"], 1),
            "engine": STATE["engine"].status(STATE["config"]["engine_variant"]),
            "downloader": DOWNLOADER.snapshot(),
            "config_file": str(paths.CONFIG_FILE),
        }

    @app.post("/api/model/download")
    async def start_download(body: dict | None = None) -> dict:
        variant = (body or {}).get("variant") or STATE["config"]["engine_variant"]
        if variant not in ("fp32", "int8"):
            variant = "fp32"
        return DOWNLOADER.start(variant)

    @app.get("/api/model/status")
    def model_status() -> dict:
        return DOWNLOADER.snapshot()

    @app.post("/api/engine/reload")
    async def engine_reload(body: dict | None = None) -> dict:
        variant = (body or {}).get("variant") or STATE["config"]["engine_variant"]
        asyncio.get_running_loop().create_task(_engine_reload(variant))
        return {"ok": True, "variant": variant}

    @app.get("/api/export")
    def export_config() -> JSONResponse:
        return JSONResponse(
            STATE["config"],
            headers={"Content-Disposition": 'attachment; filename="lunar-config.json"'})

    @app.get("/api/health")
    def health() -> PlainTextResponse:
        return PlainTextResponse("ok")

    # ------------------------------------------------- remote control + presets --

    @app.post("/api/say")
    async def api_say(body: dict | None = None) -> JSONResponse:
        body = body if isinstance(body, dict) else {}
        text = str(body.get("text", "")).strip()[:4000]
        if not text:
            return JSONResponse({"ok": False, "error": "empty text"}, status_code=400)
        mode = "queue" if body.get("mode") == "queue" else "replace"
        sent = await _broadcast({
            "type": "remote_speak", "text": text, "mode": mode, "source": "api",
        })
        return JSONResponse({"ok": True, "sent": sent, "mode": mode, "text": text})

    @app.post("/api/phrase/{label}")
    async def api_phrase(label: str, body: dict | None = None) -> JSONResponse:
        body = body if isinstance(body, dict) else {}
        want = label.strip().lower()
        phrase = next(
            (p for p in STATE["config"].get("quick_phrases", [])
             if str(p.get("label", "")).lower() == want),
            None,
        )
        if phrase is None:
            return JSONResponse({"ok": False, "error": f"unknown phrase: {label}"}, status_code=404)
        mode = "queue" if body.get("mode") == "queue" else "replace"
        sent = await _broadcast({
            "type": "remote_speak", "text": phrase["text"], "mode": mode,
            "source": "phrase", "label": phrase["label"],
        })
        return JSONResponse({"ok": True, "sent": sent, "label": phrase["label"],
                             "text": phrase["text"]})

    @app.post("/api/stop")
    async def api_stop() -> dict:
        sent = await _broadcast({"type": "remote_stop"})
        return {"ok": True, "sent": sent}

    # ----------------------------------------------------------- clip archive --

    @app.get("/api/clips")
    def get_clips() -> dict:
        return {"clips": STATE["clips"].list()}

    @app.get("/api/clips/{clip_id}.wav")
    def get_clip_wav(clip_id: str) -> Any:
        path = STATE["clips"].path(clip_id)
        if path is None:
            return JSONResponse({"ok": False, "error": "unknown clip"}, status_code=404)
        return FileResponse(str(path), media_type="audio/wav",
                            headers={"Content-Disposition": f'inline; filename="lunar-{clip_id}.wav"'})

    @app.post("/api/clips/{clip_id}/play")
    async def play_clip(clip_id: str) -> JSONResponse:
        meta = STATE["clips"].get(clip_id)
        path = STATE["clips"].path(clip_id)
        if meta is None or path is None:
            return JSONResponse({"ok": False, "error": "unknown clip"}, status_code=404)
        # Stop any in-flight speech first, so leftover chunks cannot play after the clip.
        await _cancel_speakers()
        sent = await _broadcast({
            "type": "clip", "id": clip_id, "text": meta.get("text", ""),
            "sr": meta.get("sample_rate", 24000), "first": True,
            "duration_ms": meta.get("duration_ms", 0), "source": "clip",
        })
        if sent:
            await _broadcast_bytes(path.read_bytes())
        await _broadcast_overlay({
            "type": "overlay", "event": "begin", "id": "clip-" + clip_id,
            "text": meta.get("text", ""),
        })
        await _broadcast_overlay({
            "type": "overlay", "event": "chunk", "id": "clip-" + clip_id,
            "text": meta.get("text", ""), "rms": meta.get("rms", 0.5),
            "duration_ms": meta.get("duration_ms", 0), "clip": True,
        })
        return JSONResponse({"ok": True, "sent": sent, "id": clip_id})

    @app.delete("/api/clips/{clip_id}")
    async def delete_clip(clip_id: str) -> JSONResponse:
        if not STATE["clips"].delete(clip_id):
            return JSONResponse({"ok": False, "error": "unknown clip"}, status_code=404)
        return JSONResponse({"ok": True, "id": clip_id})

    @app.get("/api/presets")
    def get_presets() -> dict:
        return {"presets": STATE["config"].get("personas", {})}

    def _find_persona(name: str) -> str | None:
        personas = STATE["config"].get("personas", {})
        if name in personas:
            return name
        low = name.strip().lower()
        for key in personas:
            if key.lower() == low:
                return key
        return None

    @app.post("/api/presets/{name}")
    async def save_preset(name: str) -> JSONResponse:
        clean_name = automation.valid_persona_name(name)
        if not clean_name:
            return JSONResponse({"ok": False, "error": "invalid preset name"}, status_code=400)
        cfg_now = STATE["config"]
        personas = dict(cfg_now.get("personas", {}))
        if clean_name not in personas and len(personas) >= automation.MAX_PERSONAS:
            return JSONResponse({"ok": False, "error": "too many presets"}, status_code=400)
        personas[clean_name] = {key: cfg_now[key] for key in automation.PERSONA_KEYS}
        clean = config.save({**cfg_now, "personas": personas})
        STATE["config"] = clean
        await _broadcast({"type": "config", "config": clean})
        return JSONResponse({"ok": True, "name": clean_name, "config": clean})

    @app.post("/api/presets/{name}/apply")
    async def apply_preset(name: str) -> JSONResponse:
        key = _find_persona(name)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown preset"}, status_code=404)
        cfg_now = STATE["config"]
        clean = config.save({**cfg_now, **cfg_now["personas"][key]})
        STATE["config"] = clean
        await _broadcast({"type": "config", "config": clean})
        return JSONResponse({"ok": True, "name": key, "config": clean})

    @app.delete("/api/presets/{name}")
    async def delete_preset(name: str) -> JSONResponse:
        key = _find_persona(name)
        if key is None:
            return JSONResponse({"ok": False, "error": "unknown preset"}, status_code=404)
        cfg_now = STATE["config"]
        personas = {k: v for k, v in cfg_now.get("personas", {}).items() if k != key}
        clean = config.save({**cfg_now, "personas": personas})
        STATE["config"] = clean
        await _broadcast({"type": "config", "config": clean})
        return JSONResponse({"ok": True, "name": key, "config": clean})

    async def _engine_reload(variant: str) -> None:
        engine = STATE["engine"]
        try:
            await engine.reload(variant)
            engine.warmup()
            print(f"[lunar] engine reloaded ({variant}) in {engine.load_ms:.0f} ms")
        except Exception as exc:  # noqa: BLE001
            print(f"[lunar] engine reload failed: {exc}")
        await _broadcast({"type": "status", "status": engine.status(variant)})

    # ------------------------------------------------------------- websocket --

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        STATE["clients"].add(ws)
        queue: asyncio.Queue = asyncio.Queue(maxsize=16)
        runner = asyncio.create_task(_runner(ws, queue))
        STATE["runners"][ws] = runner
        try:
            await ws.send_json({
                "type": "hello",
                "version": __version__,
                "config": STATE["config"],
                "status": STATE["engine"].status(STATE["config"]["engine_variant"]),
            })
            while True:
                raw = await ws.receive_text()
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = data.get("type")
                if kind == "speak":
                    mode = data.get("mode", "replace")
                    if mode == "replace":
                        _drop_queue(queue)
                        if not runner.done():
                            runner.cancel()
                            try:
                                await runner
                            except (asyncio.CancelledError, Exception):
                                pass
                            runner = asyncio.create_task(_runner(ws, queue))
                            STATE["runners"][ws] = runner
                    await queue.put({
                        "id": data.get("id") or uuid.uuid4().hex[:12],
                        "text": str(data.get("text", ""))[:4000],
                        "overrides": data.get("overrides") or None,
                    })
                elif kind == "stop":
                    _drop_queue(queue)
                    if not runner.done():
                        runner.cancel()
                        try:
                            await runner
                        except (asyncio.CancelledError, Exception):
                            pass
                        runner = asyncio.create_task(_runner(ws, queue))
                        STATE["runners"][ws] = runner
                elif kind == "subscribe":
                    if data.get("role") == "overlay":
                        STATE["overlays"].add(ws)
                        await ws.send_json({"type": "subscribed", "role": "overlay"})
                elif kind == "ping":
                    await ws.send_json({"type": "pong", "t": data.get("t")})
        except WebSocketDisconnect:
            pass
        finally:
            STATE["clients"].discard(ws)
            STATE["overlays"].discard(ws)
            STATE["runners"].pop(ws, None)
            runner.cancel()
            try:
                await runner
            except (asyncio.CancelledError, Exception):
                pass

    def _drop_queue(queue: asyncio.Queue) -> None:
        while not queue.empty():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def _runner(ws: WebSocket, queue: asyncio.Queue) -> None:
        while True:
            job = await queue.get()
            try:
                await _speak_job(ws, job)
            except asyncio.CancelledError:
                await _try_send(ws, {"type": "stopped", "id": job["id"]})
                await _broadcast_overlay({"type": "overlay", "event": "stopped", "id": job["id"]})
                raise
            except WebSocketDisconnect:
                raise
            except Exception as exc:  # noqa: BLE001
                await _try_send(ws, {"type": "error", "id": job["id"],
                                     "message": f"{type(exc).__name__}: {exc}"})

    async def _speak_job(ws: WebSocket, job: dict) -> None:
        engine = STATE["engine"]
        cfg = STATE["config"]
        text = job["text"].strip()
        if not text:
            await _try_send(ws, {"type": "error", "id": job["id"], "message": "empty text"})
            return
        overrides = None
        if job.get("overrides"):
            o = job["overrides"]
            overrides = Overrides(voice=o.get("voice"), lang=o.get("lang"),
                                  speed=o.get("speed"))
        # Make sure the session is resident before the first word.
        if not engine.stub and not engine.ready:
            loop = asyncio.get_running_loop()
            try:
                await loop.run_in_executor(None, engine.load, cfg["engine_variant"])
            except FileNotFoundError as exc:
                await _try_send(ws, {"type": "error", "id": job["id"], "message": str(exc),
                                     "code": "model_missing"})
                return
        voice_used = overrides.voice if overrides and overrides.voice else cfg["voice"]
        lang_used = overrides.lang if overrides and overrides.lang else cfg["lang"]
        speed_used = overrides.speed if overrides and overrides.speed is not None else cfg["speed"]
        await _try_send(ws, {
            "type": "begin", "id": job["id"],
            "voice": voice_used,
            "lang": lang_used,
            "speed": speed_used,
        })
        await _broadcast_overlay({
            "type": "overlay", "event": "begin", "id": job["id"],
            "voice": voice_used, "text": text,
        })
        pieces: list[np.ndarray] = []
        last_sr = 24000
        async for chunk in engine.synth_stream(text, cfg, overrides):
            payload = {
                "type": "chunk", "id": job["id"], "seq": chunk.seq,
                "sr": chunk.sample_rate, "samples": int(len(chunk.audio)),
                "synth_ms": chunk.synth_ms, "first": chunk.first,
            }
            await ws.send_json(payload)
            await ws.send_bytes(wav_bytes(chunk.audio, chunk.sample_rate))
            if cfg.get("save_clips"):
                pieces.append(np.asarray(chunk.audio, dtype=np.float32))
                last_sr = chunk.sample_rate
            await _broadcast_overlay({
                "type": "overlay",
                "event": "chunk",
                "id": job["id"],
                "seq": chunk.seq,
                "text": chunk.text,
                "rms": dsp.chunk_rms(chunk.audio),
                "duration_ms": int(len(chunk.audio) / chunk.sample_rate * 1000),
            })
        if cfg.get("save_clips") and pieces:
            full = np.concatenate(pieces)
            keep = int(cfg.get("max_clips", 30))
            try:
                await asyncio.get_running_loop().run_in_executor(
                    None,
                    lambda: STATE["clips"].save(
                        text, full, last_sr,
                        voice=voice_used, lang=lang_used, speed=speed_used, keep=keep,
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - archive must never break speech
                print(f"[lunar] clip save failed: {exc}")
        await _try_send(ws, {"type": "end", "id": job["id"],
                             "stats": engine.stats.snapshot()})
        await _broadcast_overlay({"type": "overlay", "event": "end", "id": job["id"]})

    async def _announce_loop() -> None:
        """Once a second, fire due announcements to connected live consoles."""
        while True:
            await asyncio.sleep(1.0)
            try:
                due = STATE["scheduler"].due(STATE["config"].get("announcements", []))
            except Exception:  # noqa: BLE001 - the timer must never die
                continue
            if not due or not STATE["clients"]:
                continue
            for item in due:
                await _broadcast({
                    "type": "remote_speak", "text": item["text"], "mode": "queue",
                    "source": "announcement", "label": item.get("label", ""),
                })

    async def _broadcast(message: dict) -> int:
        sent = 0
        for client in list(STATE["clients"]):
            if await _try_send(client, message):
                sent += 1
        return sent

    async def _broadcast_bytes(data: bytes) -> None:
        for client in list(STATE["clients"]):
            try:
                await client.send_bytes(data)
            except Exception:  # noqa: BLE001
                STATE["clients"].discard(client)

    async def _cancel_speakers() -> None:
        """Cancel every in-flight speak job (cancelled jobs are not archived)."""
        for task in list(STATE["runners"].values()):
            if task.done():
                continue
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _broadcast_overlay(message: dict) -> None:
        for client in list(STATE["overlays"]):
            try:
                await client.send_json(message)
            except Exception:  # noqa: BLE001
                STATE["overlays"].discard(client)

    async def _try_send(ws: WebSocket, message: dict) -> bool:
        try:
            await ws.send_json(message)
            return True
        except Exception:  # noqa: BLE001 - a dead client must not kill jobs
            STATE["clients"].discard(ws)
            return False

    # ---------------------------------------------------------------- static --

    paths.ensure_dirs()

    @app.get("/", include_in_schema=False)
    async def index_page() -> FileResponse:
        return FileResponse(str(paths.WEB_DIR / "index.html"))

    @app.get("/config", include_in_schema=False)
    async def config_page() -> FileResponse:
        return FileResponse(str(paths.WEB_DIR / "config.html"))

    @app.get("/overlay", include_in_schema=False)
    async def overlay_page() -> FileResponse:
        return FileResponse(str(paths.WEB_DIR / "overlay.html"))

    app.mount("/", StaticFiles(directory=str(paths.WEB_DIR)), name="web")
    return app
