"""Profile name and photo fall back to the legacy settings.yaml field by field (the owner, 2026-12-04).

V89 created a user_profile row holding only ``language``; the whole-row check then hid the name
and photo still kept in settings.yaml. Synthetic values only; temp DB, never the canonical one.
"""
import duckdb
import pytest

from src.services import settings_manager

LEGACY = {"profile": {"display_name": "Synthetic Owner", "avatar_url": "data:image/png;base64,AAAA"}}


class _Conn:
    def __init__(self, path):
        self._db = duckdb.connect(str(path), read_only=True)

    def execute(self, *args):
        return self._db.execute(*args)

    def close(self):
        self._db.close()


@pytest.fixture
def profile_db(tmp_path, monkeypatch):
    """Returns a writer for the single profile row of a fresh temp DB (one call per test)."""
    path = tmp_path / "profile.duckdb"
    monkeypatch.setattr("src.database.connector.connect_readonly_with_retry", lambda *a, **k: _Conn(path))
    monkeypatch.setattr(settings_manager, "load_settings", lambda: LEGACY)

    def write(**cols):
        conn = duckdb.connect(str(path))
        conn.execute("""CREATE TABLE user_profile (id INTEGER PRIMARY KEY, display_name VARCHAR,
                        avatar_base64 VARCHAR, philosophy VARCHAR, language VARCHAR, updated_at TIMESTAMP)""")
        names = ", ".join(["id", *cols])
        conn.execute(f"INSERT INTO user_profile ({names}) VALUES ({', '.join('?' * (len(cols) + 1))})",
                     [1, *cols.values()])
        conn.close()
    return write


def test_language_only_row_still_shows_the_legacy_name_and_photo(profile_db):
    profile_db(language="zh-CN")
    got = settings_manager.get_profile()
    assert got["display_name"] == "Synthetic Owner"
    assert got["avatar_url"] == LEGACY["profile"]["avatar_url"]
    assert got["language"] == "zh-CN"


def test_empty_name_written_by_a_philosophy_save_falls_back(profile_db):
    profile_db(display_name="", philosophy='{"goal": "x"}', language="zh-CN")
    got = settings_manager.get_profile()
    assert got["display_name"] == "Synthetic Owner" and got["philosophy"] == {"goal": "x"}


def test_saved_values_win_over_the_legacy_ones(profile_db):
    profile_db(display_name="New Name", avatar_base64="data:image/png;base64,BBBB")
    got = settings_manager.get_profile()
    assert got["display_name"] == "New Name" and got["avatar_url"].endswith("BBBB")


def test_a_photo_removed_on_purpose_stays_removed(profile_db):
    profile_db(display_name="New Name", avatar_base64="")
    assert settings_manager.get_profile()["avatar_url"] is None


class TestProfileRoute:
    """PUT /settings/profile through the route function; get/save stubbed, so no DB is touched."""

    def _save(self, monkeypatch, shown_avatar, **body):
        from src.api.routes import settings as route
        saved = {}
        monkeypatch.setattr(route.settings_manager, "get_profile",
                            lambda: {"display_name": "Synthetic Owner", "avatar_url": shown_avatar, "philosophy": {}})
        monkeypatch.setattr(route.settings_manager, "save_profile",
                            lambda name, avatar, philosophy=None: saved.update(name=name, avatar=avatar))
        monkeypatch.setattr(route, "mark_dirty", lambda: None)
        response = route.update_profile(route.ProfileUpdate(**body))
        return saved, response

    def test_a_name_only_save_keeps_a_removed_photo_removed(self, monkeypatch):
        saved, response = self._save(monkeypatch, None, display_name="New Name")
        assert saved == {"name": "New Name", "avatar": ""} and response.avatar_url is None

    def test_a_name_only_save_moves_the_legacy_photo_into_the_row(self, monkeypatch):
        saved, _ = self._save(monkeypatch, "data:image/png;base64,AAAA", display_name="New Name")
        assert saved["avatar"] == "data:image/png;base64,AAAA"

    def test_removing_the_photo_writes_an_empty_string(self, monkeypatch):
        saved, response = self._save(monkeypatch, "data:image/png;base64,AAAA", avatar_url="")
        assert saved["avatar"] == "" and response.avatar_url is None
