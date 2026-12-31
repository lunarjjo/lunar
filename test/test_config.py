import json

import pytest

from app import config


@pytest.fixture()
def tmp_config(tmp_path, monkeypatch):
    monkeypatch.setattr(config.paths, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config.paths, "CONFIG_DIR", tmp_path)
    config.STATE = None
    return tmp_path / "config.json"


class TestDefaults:
    def test_defaults_complete(self):
        cfg = config.sanitize({})
        for key in config.DEFAULTS:
            assert key in cfg

    def test_defaults_are_sane(self):
        cfg = config.sanitize({})
        assert cfg["voice"] == "af_heart"
        assert cfg["lang"] == "id"
        assert 0.5 <= cfg["speed"] <= 2.0


class TestSanitize:
    def test_speed_clamped(self):
        assert config.sanitize({"speed": 99})["speed"] == 2.0
        assert config.sanitize({"speed": 0.1})["speed"] == 0.5

    def test_garbage_speed(self):
        assert config.sanitize({"speed": "abc"})["speed"] == config.DEFAULTS["speed"]

    def test_invalid_choice_kept_default(self):
        assert config.sanitize({"theme": "vaporwave"})["theme"] == "dark"
        assert config.sanitize({"enter_mode": "triple"})["enter_mode"] == "enter"

    def test_invalid_lang_rejected(self):
        assert config.sanitize({"lang": "xx"})["lang"] == config.DEFAULTS["lang"]

    def test_valid_voice_accepted(self):
        assert config.sanitize({"voice": "am_michael"})["voice"] == "am_michael"

    def test_unknown_keys_ignored(self):
        assert "rm -rf" not in config.sanitize({"rm -rf": "1"})

    def test_pron_dict_cleaned(self):
        out = config.sanitize({"pron_dict": {"ok": "fine", "": "x", ("y" * 90): "z"}})
        assert out["pron_dict"] == {"ok": "fine"}

    def test_pron_dict_garbage(self):
        assert config.sanitize({"pron_dict": "nope"})["pron_dict"] == {}

    def test_bool_coercion(self):
        assert config.sanitize({"streaming": "true"})["streaming"] is True
        assert config.sanitize({"streaming": 0})["streaming"] is False


class TestPersistence:
    def test_roundtrip(self, tmp_config):
        config.save({"voice": "bf_emma", "speed": 1.3, "pron_dict": {"gg": "gee gee"}})
        loaded = config.load()
        assert loaded["voice"] == "bf_emma"
        assert loaded["speed"] == 1.3
        assert loaded["pron_dict"] == {"gg": "gee gee"}

    def test_corrupt_file_falls_back(self, tmp_config):
        tmp_config.write_text("{not json", encoding="utf-8")
        assert config.load() == dict(config.DEFAULTS)

    def test_saved_file_is_valid_json(self, tmp_config):
        config.save({"speed": 1.1})
        data = json.loads(tmp_config.read_text(encoding="utf-8"))
        assert data["speed"] == 1.1


class TestAutomationConfig:
    def test_defaults_include_disabled_sample_announcement(self):
        cfg = config.sanitize({})
        assert len(cfg["announcements"]) == 1
        assert cfg["announcements"][0]["enabled"] is False
        assert cfg["personas"] == {}

    def test_announcements_sanitized(self):
        out = config.sanitize({"announcements": [
            {"id": "promo", "label": " promo ", "text": "Follow!", "interval_min": 9999, "enabled": "true"},
            {"id": "promo", "label": "dup", "text": "Hi", "interval_min": 0},
            {"label": "", "text": "no label"},
            {"label": "x", "text": ""},
            "garbage",
        ]})
        anns = out["announcements"]
        assert len(anns) == 2
        assert anns[0] == {"id": "promo", "label": "promo", "text": "Follow!",
                           "interval_min": 1440, "enabled": True}
        assert anns[1]["id"] != "promo"  # duplicate id regenerated
        assert anns[1]["interval_min"] == 1
        assert anns[1]["enabled"] is False

    def test_announcement_id_generated_when_missing_or_bad(self):
        out = config.sanitize({"announcements": [
            {"label": "a", "text": "one"},
            {"id": "../bad", "label": "b", "text": "two", "enabled": True, "interval_min": "nope"},
        ]})
        ids = [a["id"] for a in out["announcements"]]
        assert all(len(i) == 8 for i in ids)  # generated hex ids
        assert len(set(ids)) == 2
        assert out["announcements"][1]["interval_min"] == 15

    def test_announcements_capped(self):
        many = [{"label": f"l{i}", "text": f"t{i}"} for i in range(40)]
        assert len(config.sanitize({"announcements": many})["announcements"]) == 16

    def test_announcements_garbage_falls_back(self):
        cfg = config.sanitize({"announcements": "nope"})
        assert cfg["announcements"] == config.DEFAULTS["announcements"]

    def test_personas_sanitized(self):
        out = config.sanitize({"personas": {
            "streamer": {"voice": "am_adam", "speed": 9, "eq_preset": "radio",
                         "lang": "xx", "voice_blend_b": "bad name!", "theme": "light"},
            "..bad": {"voice": "am_adam"},
            "empty": "not-a-dict",
            "quiet": {"voice_blend_enabled": "false", "voice_blend_ratio": 0.5},
        }})
        p = out["personas"]
        assert set(p) == {"streamer", "quiet"}
        assert p["streamer"] == {"voice": "am_adam", "speed": 2.0, "eq_preset": "radio"}
        assert p["quiet"] == {"voice_blend_enabled": False, "voice_blend_ratio": 0.5}

    def test_personas_capped_and_garbage(self):
        many = {f"p{i}": {"voice": "am_adam"} for i in range(30)}
        assert len(config.sanitize({"personas": many})["personas"]) == 20
        assert config.sanitize({"personas": ["not", "dict"]})["personas"] == {}

    def test_clip_config_defaults_and_clamp(self):
        cfg = config.sanitize({})
        assert cfg["save_clips"] is True and cfg["max_clips"] == 30
        assert config.sanitize({"max_clips": 9999})["max_clips"] == 200
        assert config.sanitize({"max_clips": 0})["max_clips"] == 1
        assert config.sanitize({"max_clips": "nope"})["max_clips"] == 30
        assert config.sanitize({"save_clips": "off"})["save_clips"] is False
