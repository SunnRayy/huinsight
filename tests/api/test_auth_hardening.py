"""Login limiter, bcrypt threads and the verified-token cache (docs/api-specs/auth.md)."""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import bcrypt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import bcrypt_pool, login_limiter, token_cache
from src.api.auth_cache import CachedCreds
from src.api.middleware.auth import BearerTokenMiddleware
from src.api.routes.auth import router as auth_router

PASSWORD = "demo-password"


def _creds(password: str = PASSWORD, version: int = 1) -> CachedCreds:
    return CachedCreds(configured=True, token_version=version,
                       password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt(4)).decode())


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setenv("UIS_AUTH_TOKEN", "dummy")
    app = FastAPI()  # bare app: no get_db anywhere
    app.include_router(auth_router)
    app.add_middleware(BearerTokenMiddleware)

    @app.get("/api/secret")
    async def secret():
        return {"thread": threading.current_thread().name}

    return TestClient(app)


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(value=1000.0)
    fake = SimpleNamespace(monotonic=lambda: now.value)
    monkeypatch.setattr(login_limiter, "time", fake)
    monkeypatch.setattr(token_cache, "time", fake)
    return now


# ── Login limiter ────────────────────────────────────────────────────────────

def test_too_many_failed_logins_answer_429_without_checking_the_password(app_client, clock):
    with patch("src.api.auth_cache.get", return_value=_creds()):
        for _ in range(login_limiter.MAX_FAILURES):
            assert app_client.post("/auth/login", json={"password": "wrong"}).status_code == 401
        with patch.object(bcrypt, "checkpw", side_effect=AssertionError("must not run")):
            refused = app_client.post("/auth/login", json={"password": PASSWORD})
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "TOO_MANY_LOGIN_ATTEMPTS"
        assert refused.headers["retry-after"] == "60"
        clock.value += login_limiter.WINDOW_SECONDS
        assert app_client.post("/auth/login", json={"password": PASSWORD}).status_code == 200


def test_a_successful_login_clears_the_count(app_client):
    with patch("src.api.auth_cache.get", return_value=_creds()):
        for _ in range(3):
            for _ in range(login_limiter.MAX_FAILURES - 1):
                assert app_client.post("/auth/login", json={"password": "wrong"}).status_code == 401
            assert app_client.post("/auth/login", json={"password": PASSWORD}).status_code == 200


def test_parallel_guesses_count_before_their_check_finishes():
    results = [login_limiter.begin_attempt("1.2.3.4") for _ in range(login_limiter.MAX_FAILURES + 5)]
    assert results.count(None) == login_limiter.MAX_FAILURES
    assert login_limiter.begin_attempt("5.6.7.8") is None


def test_window_slides(clock):
    for _ in range(login_limiter.MAX_FAILURES):
        assert login_limiter.begin_attempt("a") is None
        clock.value += 5
    assert login_limiter.begin_attempt("a") == 10  # the first failure is 50 s old
    clock.value += 10
    assert login_limiter.begin_attempt("a") is None


def test_a_flood_of_addresses_cannot_grow_the_table(clock):
    for n in range(login_limiter.MAX_CLIENTS * 2):
        login_limiter.begin_attempt(f"10.0.{n // 256}.{n % 256}")
    assert login_limiter.tracked_clients() == login_limiter.MAX_CLIENTS
    clock.value += login_limiter.WINDOW_SECONDS + 1
    login_limiter.begin_attempt("new")
    assert login_limiter.tracked_clients() == 1


def _request(peer, forwarded=None):
    headers = {} if forwarded is None else {"x-forwarded-for": forwarded}
    return SimpleNamespace(client=SimpleNamespace(host=peer) if peer else None, headers=headers)


def test_client_address(monkeypatch):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    # Not behind Google's front end: the header is the caller's own text, so it is ignored.
    assert login_limiter.client_key(_request("127.0.0.1", "9.9.9.9")) == "127.0.0.1"
    assert login_limiter.client_key(_request(None)) == "unknown"
    monkeypatch.setenv("K_SERVICE", "uis")
    # Google appends the real address last; what a caller puts in front changes nothing.
    assert login_limiter.client_key(_request("169.254.1.1", "1.1.1.1, 203.0.113.7")) == "203.0.113.7"
    assert login_limiter.client_key(_request("169.254.1.1", "2.2.2.2, 203.0.113.7")) == "203.0.113.7"
    assert login_limiter.client_key(_request("169.254.1.1")) == "169.254.1.1"
    # One IPv6 subscriber owns a whole /64.
    assert (login_limiter.client_key(_request("x", "2001:db8:1:2::1"))
            == login_limiter.client_key(_request("x", "2001:db8:1:2:ffff::9")) == "2001:db8:1:2::/64")


# ── bcrypt threads ───────────────────────────────────────────────────────────

def test_bcrypt_runs_on_its_own_threads(app_client):
    seen = []
    real = bcrypt.checkpw

    def spy(*args):
        seen.append(threading.current_thread().name)
        return real(*args)

    with patch("src.api.auth_cache.get", return_value=_creds()), patch.object(bcrypt, "checkpw", side_effect=spy):
        assert app_client.post("/auth/login", json={"password": PASSWORD}).status_code == 200
        assert app_client.get("/api/secret", headers={"Authorization": f"Bearer {PASSWORD}.1"}).status_code == 200
    assert len(seen) == 2 and all(name.startswith("uis-bcrypt") for name in seen)


def test_event_loop_keeps_running_and_at_most_two_checks_run_at_once():
    lock, active, peak = threading.Lock(), [0], [0]

    def slow(*_args):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return True

    async def scenario():
        with patch.object(bcrypt, "checkpw", side_effect=slow):
            checks = asyncio.gather(*(bcrypt_pool.checkpw(b"p", b"h") for _ in range(6)))
            ticks = 0
            while not checks.done():
                await asyncio.sleep(0.005)
                ticks += 1
            return await checks, ticks

    results, ticks = asyncio.run(scenario())
    assert results == [True] * 6 and peak[0] == bcrypt_pool.MAX_WORKERS == 2
    assert ticks >= 5


# ── Verified-token cache ─────────────────────────────────────────────────────

def _get(client, token):
    return client.get("/api/secret", headers={"Authorization": f"Bearer {token}"}).status_code


def test_second_request_skips_bcrypt_and_a_wrong_token_never_does(app_client):
    with patch("src.api.auth_cache.get", return_value=_creds()), \
            patch.object(bcrypt, "checkpw", side_effect=bcrypt.checkpw) as check:
        assert [_get(app_client, f"{PASSWORD}.1") for _ in range(3)] == [200] * 3
        assert check.call_count == 1
        assert [_get(app_client, "wrong.1") for _ in range(3)] == [401] * 3
        assert check.call_count == 4
    assert token_cache.size() == 1  # failures are not stored


def test_password_change_and_logout_stop_a_cached_token(app_client):
    old = _creds()
    token = f"{PASSWORD}.1"
    with patch("src.api.auth_cache.get", return_value=old):
        assert _get(app_client, token) == 200
    # The cache is deliberately NOT cleared: its key alone must be enough.
    with patch("src.api.auth_cache.get", return_value=replace(old, token_version=2)):
        assert _get(app_client, token) == 401
    with patch("src.api.auth_cache.get", return_value=_creds("another-password", 1)):
        assert _get(app_client, token) == 401
    with patch("src.api.auth_cache.get", return_value=None):
        assert _get(app_client, token) == 401


def test_other_spellings_of_a_cached_token_are_checked_in_full(app_client):
    with patch("src.api.auth_cache.get", return_value=_creds()):
        assert _get(app_client, f"{PASSWORD}.1") == 200
        with patch.object(bcrypt, "checkpw", return_value=False) as check:
            for token in (f"{PASSWORD}x.1", f"{PASSWORD}.01", f" {PASSWORD}.1", PASSWORD, f"{PASSWORD}.", f"{PASSWORD}.x"):
                assert _get(app_client, token) == 401, token
        assert check.call_count >= 2


def test_routes_that_change_credentials_clear_the_cache(app_client):
    creds = _creds()
    db = MagicMock()
    db.execute.return_value.fetchone.side_effect = [(creds.password_hash, 1), (2,)]
    headers = {"Authorization": f"Bearer {PASSWORD}.1"}
    with patch("src.api.auth_cache.get", return_value=creds), patch("src.api.auth_cache.refresh_from_db"), \
            patch("src.api.routes.auth.DatabaseConnector", return_value=db):
        body = {"current_password": PASSWORD, "new_password": "next-password"}
        assert app_client.post("/auth/change-password", json=body, headers=headers).status_code == 200
        assert token_cache.size() == 0
        assert _get(app_client, f"{PASSWORD}.1") == 200 and token_cache.size() == 1
        assert app_client.post("/auth/logout-all", headers=headers).status_code == 200
        assert token_cache.size() == 0


def test_cache_expires_is_bounded_and_holds_no_token(clock):
    token_cache.remember("hash", 1, "secret-token.1")
    assert token_cache.contains("hash", 1, "secret-token.1")
    assert "secret-token" not in repr(token_cache._entries)
    clock.value += token_cache.TTL_SECONDS
    assert not token_cache.contains("hash", 1, "secret-token.1") and token_cache.size() == 0
    for n in range(token_cache.MAX_ENTRIES + 10):
        token_cache.remember("hash", 1, f"t{n}.1")
    assert token_cache.size() == token_cache.MAX_ENTRIES
    assert not token_cache.contains("hash", 1, "t0.1") and token_cache.contains("hash", 1, "t73.1")
