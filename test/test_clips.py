"""Unit tests for the clip archive (file layout, metadata, pruning, safety)."""
import json

import numpy as np
import pytest

from app import clips


def tone(seconds: float = 0.4, sr: int = 24000, freq: float = 440.0) -> np.ndarray:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    return (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


@pytest.fixture()
def store(tmp_path):
    return clips.ClipStore(tmp_path / "clips")


def test_save_and_list_roundtrip(store):
    meta = store.save("Halo guys!", tone(), 24000, voice="af_heart", lang="id", speed=1.1)
    assert meta is not None
    assert clips.CLIP_ID.match(meta["id"])
    wav = store.path(meta["id"])
    assert wav is not None and wav.read_bytes()[:4] == b"RIFF"
    assert meta["file"] == f"{meta['id']}.wav"
    listed = store.list()
    assert len(listed) == 1
    clip = listed[0]
    assert clip["text"] == "Halo guys!" and clip["voice"] == "af_heart"
    assert clip["lang"] == "id" and clip["speed"] == 1.1
    assert clip["duration_ms"] == 400
    assert 0.0 <= clip["rms"] <= 1.0
    assert clip["bytes"] == len(wav.read_bytes())
    assert store.get(meta["id"])["text"] == "Halo guys!"


def test_empty_audio_or_bad_rate_rejected(store):
    assert store.save("x", np.zeros(0, dtype=np.float32), 24000) is None
    assert store.save("x", tone(), 0) is None
    assert store.list() == []


def test_traversal_and_bad_ids_rejected(store):
    store.save("ok", tone(), 24000)
    for bad in ("../x", "abc", "ABCDEF12", "a/b/c", "", None):
        assert store.get(bad) is None  # type: ignore[arg-type]
        assert store.path(bad) is None  # type: ignore[arg-type]
        assert store.delete(bad) is False  # type: ignore[arg-type]


def test_delete_removes_files(store):
    meta = store.save("one", tone(), 24000)
    assert store.delete(meta["id"]) is True
    assert store.delete(meta["id"]) is False
    assert store.list() == []
    assert store.path(meta["id"]) is None
    assert list(store.dir.glob("*")) == []


def test_prune_keeps_newest(store):
    ids = []
    for i in range(4):
        meta = store.save(f"line {i}", tone(), 24000, keep=2)
        assert meta is not None
        ids.append(meta["id"])
    listed = store.list()
    assert len(listed) == 2
    assert ids[-1] in {m["id"] for m in listed}
    assert len(list(store.dir.glob("*.wav"))) == 2
    assert len(list(store.dir.glob("*.json"))) == 2


def test_corrupt_sidecars_ignored(store):
    meta = store.save("ok", tone(), 24000)
    (store.dir / "deadbeef.json").write_text("{broken", encoding="utf-8")
    (store.dir / "00000000.json").write_text(json.dumps({"id": "00000000"}), encoding="utf-8")
    listed = store.list()
    assert [m["id"] for m in listed] == [meta["id"]]


def test_text_is_normalized_and_capped(store):
    meta = store.save("  halo\n\nguys   apa kabar  ", tone(), 24000)
    assert meta["text"] == "halo guys apa kabar"
    long_meta = store.save("x" * 5000, tone(), 24000)
    assert len(long_meta["text"]) == 4000


def test_missing_directory_lists_empty(tmp_path):
    store = clips.ClipStore(tmp_path / "not-created")
    assert store.list() == []
    assert store.get("deadbeef") is None
