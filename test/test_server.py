"""End-to-end server tests over HTTP + WebSocket using the stub engine.

Exercises the exact protocol the browser consoles speak: hello, config
broadcast, speak -> begin -> (chunk json + binary wav)* -> end, stop, errors.
"""
import json
import struct

import pytest
from fastapi.testclient import TestClient

from app.server import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from app import config as config_mod
    monkeypatch.setattr(config_mod.paths, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config_mod.paths, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_mod.paths, "CLIPS_DIR", tmp_path / "clips")
    app = create_app(stub=True)
    with TestClient(app) as c:
        yield c


def test_health(client):
    assert client.get("/api/health").text == "ok"


def test_config_roundtrip(client):
    before = client.get("/api/config").json()
    assert before["voice"] == "af_heart"
    after = client.post("/api/config", json={"speed": 1.4, "voice": "bf_emma"}).json()
    assert after["speed"] == 1.4 and after["voice"] == "bf_emma"
    again = client.get("/api/config").json()
    assert again["speed"] == 1.4


def test_config_sanitized(client):
    out = client.post("/api/config", json={"speed": 99, "theme": "neon"}).json()
    assert out["speed"] == 2.0
    assert out["theme"] == "dark"


def test_config_reset(client):
    client.post("/api/config", json={"voice": "bf_emma", "speed": 1.8})
    out = client.post("/api/config", json={"reset": True}).json()
    assert out["voice"] == "af_heart"
    assert out["speed"] == 1.0


def test_voices_catalog(client):
    data = client.get("/api/voices").json()
    names = [v["name"] for v in data["voices"]]
    assert "af_heart" in names and "am_michael" in names
    zh = [v for v in data["voices"] if v["name"].startswith("z")][0]
    assert zh["supported"] is False


def test_status_shape(client):
    st = client.get("/api/status").json()
    assert st["engine"]["stub"] is True
    assert "version" in st and "downloader" in st


def test_index_served(client):
    html = client.get("/").text
    assert "lunar" in html and "say" in html


def test_config_page_served(client):
    html = client.get("/config").text
    assert "voice" in html and "pronunciation" in html


def test_static_assets(client):
    assert client.get("/assets/live.js").status_code == 200
    assert client.get("/assets/style.css").status_code == 200
    assert client.get("/assets/config.js").status_code == 200
    assert client.get("/assets/overlay.js").status_code == 200


def test_overlay_page_served(client):
    html = client.get("/overlay").text
    assert "obs overlay" in html and "overlay.js" in html


def test_eq_presets_endpoint(client):
    data = client.get("/api/eq-presets").json()
    assert "broadcast" in data["presets"] and "flat" in data["presets"]


def test_v2_config_sanitization(client):
    out = client.post("/api/config", json={
        "voice_blend_enabled": True,
        "voice_blend_b": "am_adam",
        "voice_blend_ratio": 5.0,
        "eq_preset": "invalid_eq",
        "quick_phrases": [{"label": "hi", "text": "hello"}, {"label": "", "text": "skip"}],
    }).json()
    assert out["voice_blend_enabled"] is True
    assert out["voice_blend_b"] == "am_adam"
    assert out["voice_blend_ratio"] == 1.0
    assert out["eq_preset"] == "flat"
    assert out["quick_phrases"] == [{"label": "hi", "text": "hello"}]


def _read_chunk(ws):
    """Receive one protocol event: json or binary wav."""
    msg = ws.receive()
    if "bytes" in msg and msg["bytes"] is not None:
        return {"binary": msg["bytes"]}
    return {"json": json.loads(msg["text"])}


class TestSpeechProtocol:
    def test_speak_full_flow(self, client):
        with client.websocket_connect("/ws") as ws:
            hello = json.loads(ws.receive_text())
            assert hello["type"] == "hello"
            assert hello["config"]["voice"] == "af_heart"

            ws.send_text(json.dumps({"type": "speak", "text": "Halo guys, tes satu dua.", "id": "j1"}))
            begin = json.loads(ws.receive_text())
            assert begin["type"] == "begin" and begin["id"] == "j1"

            n_binary = 0
            while True:
                msg = ws.receive()
                if "bytes" in msg and msg["bytes"] is not None:
                    blob = msg["bytes"]
                    assert blob[:4] == b"RIFF"
                    assert struct.unpack("<I", blob[4:8])[0] == len(blob) - 8
                    n_binary += 1
                    continue
                data = json.loads(msg["text"])
                if data["type"] == "chunk":
                    assert data["id"] == "j1"
                    assert data["sr"] == 24000
                    continue
                assert data["type"] == "end"
                assert data["id"] == "j1"
                break
            assert n_binary >= 2  # fast first chunk splits this line

    def test_error_on_empty(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            ws.send_text(json.dumps({"type": "speak", "text": "   ", "id": "j2"}))
            data = json.loads(ws.receive_text())
            assert data["type"] == "error" and data["id"] == "j2"

    def test_stop_interrupts(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            ws.send_text(json.dumps({"type": "speak", "text": "satu. dua. tiga. empat.", "id": "j3"}))
            # read until first chunk arrives, then stop
            got_chunk = False
            while True:
                msg = ws.receive()
                if "bytes" in msg and msg["bytes"] is not None:
                    ws.send_text(json.dumps({"type": "stop"}))
                    got_chunk = True
                    continue
                data = json.loads(msg["text"])
                if data["type"] in ("begin", "chunk"):
                    continue
                assert data["type"] in ("stopped", "end")
                assert got_chunk
                break

    def test_config_broadcast_reaches_socket(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            # a REST config change broadcasts to connected consoles
            client.post("/api/config", json={"voice": "am_adam"})
            data = json.loads(ws.receive_text())
            assert data["type"] == "config"
            assert data["config"]["voice"] == "am_adam"

    def test_ping(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            ws.send_text(json.dumps({"type": "ping", "t": 42}))
            data = json.loads(ws.receive_text())
            assert data == {"type": "pong", "t": 42}

    def test_remote_say_broadcasts_to_console(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            res = client.post("/api/say", json={"text": "Halo dari Stream Deck!", "mode": "queue"})
            assert res.status_code == 200
            body = res.json()
            assert body["ok"] is True and body["sent"] >= 1 and body["mode"] == "queue"
            data = json.loads(ws.receive_text())
            assert data == {"type": "remote_speak", "text": "Halo dari Stream Deck!",
                            "mode": "queue", "source": "api"}

    def test_remote_say_rejects_empty(self, client):
        res = client.post("/api/say", json={"text": "   "})
        assert res.status_code == 400 and res.json()["ok"] is False

    def test_remote_phrase_by_label(self, client):
        client.post("/api/config", json={"quick_phrases": [
            {"label": "brb", "text": "Sebentar ya!"}, {"label": "gg", "text": "GGWP!"},
        ]})
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            res = client.post("/api/phrase/BRB")
            assert res.status_code == 200
            assert res.json()["label"] == "brb"
            data = json.loads(ws.receive_text())
            assert data["type"] == "remote_speak" and data["text"] == "Sebentar ya!"
            assert data["source"] == "phrase" and data["mode"] == "replace"

    def test_remote_phrase_unknown_is_404(self, client):
        res = client.post("/api/phrase/nope")
        assert res.status_code == 404 and res.json()["ok"] is False

    def test_remote_stop_reaches_console(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            res = client.post("/api/stop")
            assert res.json()["ok"] is True and res.json()["sent"] >= 1
            assert json.loads(ws.receive_text()) == {"type": "remote_stop"}

    def test_preset_save_apply_delete(self, client):
        client.post("/api/config", json={"voice": "bf_emma", "speed": 1.6,
                                           "eq_preset": "warm", "voice_blend_enabled": True})
        saved = client.post("/api/presets/streamer").json()
        assert saved["ok"] is True and saved["name"] == "streamer"
        preset = saved["config"]["personas"]["streamer"]
        assert preset["voice"] == "bf_emma" and preset["speed"] == 1.6
        assert preset["eq_preset"] == "warm" and preset["voice_blend_enabled"] is True
        assert "theme" not in preset

        # change the live voice, then apply the preset via WS broadcast
        client.post("/api/config", json={"voice": "am_adam", "speed": 0.8, "eq_preset": "flat"})
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            applied = client.post("/api/presets/streamer/apply").json()
            assert applied["ok"] is True
            assert applied["config"]["voice"] == "bf_emma"
            assert applied["config"]["speed"] == 1.6
            assert applied["config"]["eq_preset"] == "warm"
            msg = json.loads(ws.receive_text())
            assert msg["type"] == "config" and msg["config"]["voice"] == "bf_emma"

        assert client.get("/api/presets").json()["presets"]["streamer"]["voice"] == "bf_emma"
        # case-insensitive apply works too
        assert client.post("/api/presets/STREAMER/apply").status_code == 200

        deleted = client.delete("/api/presets/streamer").json()
        assert deleted["ok"] is True and "streamer" not in deleted["config"]["personas"]
        assert client.post("/api/presets/streamer/apply").status_code == 404
        assert client.delete("/api/presets/streamer").status_code == 404

    def test_preset_rejects_bad_name(self, client):
        res = client.post("/api/presets/bad%20name%21")
        assert res.status_code == 400 and res.json()["ok"] is False

    def test_config_page_has_automation(self, client):
        html = client.get("/config").text
        assert "scheduled announcements" in html and "persona presets" in html
        assert "/api/say" in html
        assert "clip archive" in html and "clipTable" in html
        js = client.get("/assets/live.js").text
        assert "remote_speak" in js and "remote_stop" in js
        assert 'case "clip"' in js

    def test_overlay_receives_live_events(self, client):
        with client.websocket_connect("/ws") as overlay_ws:
            overlay_ws.receive_text()  # hello
            overlay_ws.send_text(json.dumps({"type": "subscribe", "role": "overlay"}))
            sub = json.loads(overlay_ws.receive_text())
            assert sub == {"type": "subscribed", "role": "overlay"}

            with client.websocket_connect("/ws") as speaker_ws:
                speaker_ws.receive_text()  # hello
                speaker_ws.send_text(json.dumps({"type": "speak", "text": "Halo OBS!", "id": "ov1"}))

                events = []
                while True:
                    msg = overlay_ws.receive_text()
                    data = json.loads(msg)
                    if data.get("type") == "overlay" and data.get("id") == "ov1":
                        events.append(data)
                        if data["event"] == "end":
                            break

                kinds = [e["event"] for e in events]
                assert kinds[0] == "begin"
                assert "chunk" in kinds
                assert kinds[-1] == "end"
                chunk_ev = next(e for e in events if e["event"] == "chunk")
                assert chunk_ev["text"] == "Halo OBS!"
                assert 0.0 <= chunk_ev["rms"] <= 1.0


def _speak_line(ws, text, jid="job"):
    """Send a speak job and drain until its end event."""
    ws.send_text(json.dumps({"type": "speak", "text": text, "id": jid}))
    while True:
        msg = ws.receive()
        if "bytes" in msg and msg["bytes"] is not None:
            continue
        data = json.loads(msg["text"])
        assert data["type"] != "error", data
        if data["type"] == "end":
            return


class TestClipArchive:
    def test_speak_saves_clip_and_serves_wav(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()  # hello
            _speak_line(ws, "Halo guys, ini klip pertama.", "clip1")
        clips = client.get("/api/clips").json()["clips"]
        assert len(clips) == 1
        clip = clips[0]
        assert clip["text"] == "Halo guys, ini klip pertama."
        assert clip["voice"] == "af_heart" and clip["lang"] == "id"
        assert clip["duration_ms"] > 0 and clip["bytes"] > 44
        wav = client.get(f"/api/clips/{clip['id']}.wav")
        assert wav.status_code == 200
        assert wav.headers["content-type"].startswith("audio/wav")
        assert wav.content[:4] == b"RIFF"
        assert len(wav.content) == clip["bytes"]

    def test_save_clips_disabled(self, client):
        client.post("/api/config", json={"save_clips": False})
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            _speak_line(ws, "Tidak disimpan.", "nosave")
        assert client.get("/api/clips").json()["clips"] == []

    def test_max_clips_prunes_oldest(self, client):
        client.post("/api/config", json={"max_clips": 2})
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            for i in range(3):
                _speak_line(ws, f"Baris nomor {i}.", f"p{i}")
        clips = client.get("/api/clips").json()["clips"]
        assert len(clips) == 2
        assert clips[0]["text"] == "Baris nomor 2."

    def test_replay_clip_streams_saved_audio(self, client):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            _speak_line(ws, "Satu dua tiga.", "c2")
        clip = client.get("/api/clips").json()["clips"][0]
        saved = client.get(f"/api/clips/{clip['id']}.wav").content

        with client.websocket_connect("/ws") as ws, client.websocket_connect("/ws") as ov:
            ws.receive_text()
            ov.receive_text()
            ov.send_text(json.dumps({"type": "subscribe", "role": "overlay"}))
            assert json.loads(ov.receive_text())["type"] == "subscribed"
            res = client.post(f"/api/clips/{clip['id']}/play")
            assert res.status_code == 200 and res.json()["ok"] is True
            assert res.json()["sent"] >= 1

            first = ws.receive()
            meta = json.loads(first["text"])
            assert meta["type"] == "clip" and meta["id"] == clip["id"]
            assert meta["text"] == clip["text"] and meta["first"] is True
            blob = ws.receive()
            assert blob["bytes"] == saved

            events = []
            while len(events) < 2:
                msg = ov.receive()
                if "bytes" in msg and msg["bytes"] is not None:
                    continue
                data = json.loads(msg["text"])
                if data.get("type") == "overlay" and data.get("event") in ("begin", "chunk"):
                    events.append(data)
            assert events[0]["event"] == "begin" and events[0]["text"] == clip["text"]
            assert events[1]["event"] == "chunk" and events[1]["clip"] is True
            assert events[1]["duration_ms"] == clip["duration_ms"]

    def test_unknown_clip_404_and_delete(self, client):
        assert client.get("/api/clips/deadbeef.wav").status_code == 404
        assert client.post("/api/clips/deadbeef/play").status_code == 404
        assert client.delete("/api/clips/deadbeef").status_code == 404
        assert client.get("/api/clips/../etc/passwd.wav").status_code == 404

        with client.websocket_connect("/ws") as ws:
            ws.receive_text()
            _speak_line(ws, "Hapus aku.", "d1")
        clip = client.get("/api/clips").json()["clips"][0]
        res = client.delete(f"/api/clips/{clip['id']}").json()
        assert res["ok"] is True
        assert client.get("/api/clips").json()["clips"] == []
        assert client.get(f"/api/clips/{clip['id']}.wav").status_code == 404
        assert client.delete(f"/api/clips/{clip['id']}").status_code == 404

    def test_replay_cancels_inflight_speech(self, tmp_path, monkeypatch):
        """Replaying a clip must stop a running speak job on the server too."""
        import asyncio

        from app import config as config_mod
        from app.engine import LunarEngine
        from app.server import create_app

        class SlowEngine(LunarEngine):
            async def synth_stream(self, text, cfg, overrides=None):
                async for chunk in LunarEngine.synth_stream(self, text, cfg, overrides):
                    await asyncio.sleep(0.08)
                    yield chunk

        monkeypatch.setattr(config_mod.paths, "CONFIG_FILE", tmp_path / "config.json")
        monkeypatch.setattr(config_mod.paths, "CONFIG_DIR", tmp_path)
        monkeypatch.setattr(config_mod.paths, "CLIPS_DIR", tmp_path / "clips")
        app = create_app(engine=SlowEngine(stub=True))
        with TestClient(app) as c:
            with c.websocket_connect("/ws") as ws:
                ws.receive_text()
                _speak_line(ws, "Klip untuk replay.", "seed")
            clip = c.get("/api/clips").json()["clips"][0]
            saved = c.get(f"/api/clips/{clip['id']}.wav").content
            with c.websocket_connect("/ws") as ws:
                ws.receive_text()
                ws.send_text(json.dumps({
                    "type": "speak", "id": "long1",
                    "text": "satu. dua. tiga. empat. lima. enam.",
                }))
                # wait for the first audio bytes of the long line, then replay
                while True:
                    msg = ws.receive()
                    if "bytes" in msg and msg["bytes"] is not None:
                        break
                res = c.post(f"/api/clips/{clip['id']}/play")
                assert res.status_code == 200 and res.json()["ok"] is True
                events = []
                blob = None
                while blob is None:
                    msg = ws.receive()
                    if "bytes" in msg and msg["bytes"] is not None:
                        blob = msg["bytes"]
                        break
                    data = json.loads(msg["text"])
                    if data["type"] in ("stopped", "clip"):
                        events.append(data["type"])
                assert events.index("stopped") < events.index("clip")
                assert blob == saved  # the only audio after cancel is the clip itself
            # the cancelled job left no extra clip behind
            assert len(c.get("/api/clips").json()["clips"]) == 1
