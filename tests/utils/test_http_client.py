"""Retry options of the shared HTTP client: the defaults never change, each option does what it says.

A local server on 127.0.0.1 answers; nothing leaves the machine.
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from src.utils import http_client
from src.utils.http_client import get_session, http_get


@pytest.fixture
def server():
    """``plan`` holds (status, headers) per request; the last one repeats. ``hits`` counts requests."""
    state = {"plan": [(200, {})], "hits": 0, "delay": 0.0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers = state["plan"][min(state["hits"], len(state["plan"]) - 1)]
            state["hits"] += 1
            time.sleep(state["delay"])
            try:
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except OSError:
                pass                       # the client gave up first

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/"
    yield state
    httpd.shutdown()
    thread.join()
    httpd.server_close()


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    http_client._local.__dict__.clear()
    yield
    http_client._local.__dict__.clear()


def test_default_retry_policy_is_unchanged():
    retry = get_session().get_adapter("https://example.com").max_retries
    assert (retry.total, retry.connect, retry.read, retry.status, retry.other) == (2, None, None, None, None)
    assert retry.backoff_factor == 0.5
    assert list(retry.status_forcelist) == [429, 500, 502, 503, 504]
    assert set(retry.allowed_methods) == {"GET", "POST"}
    assert retry.respect_retry_after_header is True and retry.raise_on_status is False
    assert get_session() is get_session()
    assert get_session().headers["User-Agent"] == http_client._BROWSER_UA


def test_default_still_retries_twice_and_returns_the_last_response(server):
    server["plan"] = [(503, {})]
    assert http_get(server["url"]).status_code == 503
    assert server["hits"] == 3


def test_default_still_obeys_retry_after(server):
    server["plan"] = [(429, {"Retry-After": "1"}), (200, {})]
    started = time.monotonic()
    assert http_get(server["url"]).status_code == 200
    assert time.monotonic() - started >= 0.9


@pytest.mark.parametrize("status", [429, 503])
def test_no_status_retry_returns_at_once_whatever_retry_after_says(server, status):
    server["plan"] = [(status, {"Retry-After": "7200"})]
    started = time.monotonic()
    response = http_get(server["url"], retry_statuses=False, respect_retry_after=False)
    assert (response.status_code, server["hits"]) == (status, 1)
    assert time.monotonic() - started < 2


def test_no_status_retry_alone_is_enough(server):
    server["plan"] = [(429, {"Retry-After": "7200"})]
    assert http_get(server["url"], retry_statuses=False).status_code == 429
    assert server["hits"] == 1


def test_retry_after_can_be_ignored_or_capped(server):
    server["plan"] = [(429, {"Retry-After": "7200"}), (200, {})]
    started = time.monotonic()
    assert http_get(server["url"], respect_retry_after=False).status_code == 200
    server["hits"] = 0
    assert http_get(server["url"], max_retry_after=0.2).status_code == 200
    assert time.monotonic() - started < 5


def test_no_connection_retry_raises_a_timeout_after_one_request(server):
    server["delay"] = 0.6
    with pytest.raises(requests.Timeout):
        http_get(server["url"], timeout=(1, 0.2), retry_connection=False)
    time.sleep(0.7)
    assert server["hits"] == 1


def test_no_connection_retry_on_a_refused_connection():
    started = time.monotonic()
    with pytest.raises(requests.ConnectionError):
        http_get("http://127.0.0.1:9/", timeout=1, retry_connection=False)
    assert time.monotonic() - started < 1


def test_option_sessions_do_not_replace_the_default_one():
    default = get_session()
    assert get_session(retry_statuses=False) is not default
    assert get_session() is default
