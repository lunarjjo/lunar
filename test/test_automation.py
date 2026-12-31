"""Unit tests for the announcement scheduler — pure logic, fake clock."""
from app import automation


def _ann(aid="ann1", **overrides):
    base = {"id": aid, "label": "promo", "text": "Follow stream!", "interval_min": 10, "enabled": True}
    base.update(overrides)
    return base


def test_first_sight_arms_but_never_fires():
    s = automation.AnnouncementScheduler()
    assert s.due([_ann()], now=1000.0) == []
    assert s.pending() == {"ann1": 1000.0 + 600.0}


def test_fires_once_when_deadline_reached():
    s = automation.AnnouncementScheduler()
    s.due([_ann()], now=0.0)
    assert s.due([_ann()], now=599.0) == []
    fired = s.due([_ann()], now=600.0)
    assert [item["id"] for item in fired] == ["ann1"]
    # not again inside the next interval
    assert s.due([_ann()], now=600.5) == []
    assert s.due([_ann()], now=1199.0) == []
    assert len(s.due([_ann()], now=1200.0)) == 1


def test_missed_slots_do_not_burst():
    s = automation.AnnouncementScheduler()
    s.due([_ann()], now=0.0)
    fired = s.due([_ann()], now=5000.0)
    assert len(fired) == 1
    # countdown restarts from the late tick, not from the old deadline
    assert s.due([_ann()], now=5001.0) == []
    assert len(s.due([_ann()], now=5600.0)) == 1


def test_disabled_is_skipped_and_rearms_when_enabled():
    s = automation.AnnouncementScheduler()
    s.due([_ann()], now=0.0)
    off = _ann(enabled=False)
    assert s.due([off], now=1000.0) == []
    assert s.pending() == {}
    # enabling again arms a fresh timer instead of firing at once
    assert s.due([_ann()], now=1001.0) == []
    assert s.due([_ann()], now=1600.0) == []
    assert len(s.due([_ann()], now=1601.0)) == 1


def test_removed_announcement_is_forgotten():
    s = automation.AnnouncementScheduler()
    s.due([_ann()], now=0.0)
    assert s.due([], now=1.0) == []
    assert s.pending() == {}
    assert s.due([_ann()], now=2.0) == []
    assert len(s.due([_ann()], now=602.0)) == 1


def test_multiple_announcements_are_independent():
    s = automation.AnnouncementScheduler()
    a, b = _ann("aaaa", interval_min=1), _ann("bbbb", interval_min=5, text="other")
    s.due([a, b], now=0.0)
    assert [i["id"] for i in s.due([a, b], now=60.0)] == ["aaaa"]
    assert s.due([a, b], now=120.0)[0]["id"] == "aaaa"
    assert s.due([a, b], now=300.0)[0]["id"] == "aaaa"
    # 300s: both due at once (a ran at 300, b armed at 300)
    s2 = automation.AnnouncementScheduler()
    s2.due([a, b], now=0.0)
    fired = s2.due([a, b], now=301.0)
    assert sorted(i["id"] for i in fired) == ["aaaa", "bbbb"]


def test_interval_bounds_and_garbage():
    s = automation.AnnouncementScheduler()
    s.due([_ann(interval_min=99999)], now=0.0)
    assert s.pending()["ann1"] == automation.MAX_INTERVAL_MIN * 60.0
    s2 = automation.AnnouncementScheduler()
    s2.due([_ann(interval_min=0)], now=0.0)
    assert s2.pending()["ann1"] == automation.MIN_INTERVAL_MIN * 60.0
    s3 = automation.AnnouncementScheduler()
    s3.due([_ann(interval_min="nope")], now=0.0)
    assert s3.pending()["ann1"] == 15 * 60.0


def test_malformed_items_ignored():
    s = automation.AnnouncementScheduler()
    assert s.due([None, "x", {"id": ""}, {}], now=0.0) == []  # type: ignore[list-item]
    assert s.pending() == {}


def test_injectable_clock():
    now = [0.0]
    s = automation.AnnouncementScheduler(clock=lambda: now[0])
    s.due([_ann()])
    now[0] = 600.0
    assert len(s.due([_ann()])) == 1


def test_persona_name_validation():
    assert automation.valid_persona_name("streamer") == "streamer"
    assert automation.valid_persona_name("  Night Mode 1 ") == "Night Mode 1"
    assert automation.valid_persona_name("") == ""
    assert automation.valid_persona_name("../evil") == ""
    assert automation.valid_persona_name("a" * 30) == ""
    assert automation.valid_persona_name("-bad") == ""
