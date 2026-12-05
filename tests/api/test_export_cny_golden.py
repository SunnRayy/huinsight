"""CNY goldens of the AI-context export and the Compass markdown on the Tier D fixture
(text-outputs-currency.md T17 items 1 and 11; WS-5e session 5e-6).

The files in ``golden/export/`` were captured at HEAD ``747ba883``, before session 5e-6 changed any source
file. In the CNY view the export must stay identical apart from the T10.2 amounts line and ``—`` for a
figure that printed ``¥0`` for an unknown (none on this fixture); the Compass markdown body must stay
identical apart from the envelope keys. ``Generated:`` and ``generated_at`` (wall clock) are normalised.
Recapture, with the lead's OK and a diff that shows only those:
``UIS_CAPTURE_EXPORT_GOLDENS=1 pytest tests/api/test_export_cny_golden.py -n 0``.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td

GOLDEN_DIR = Path(__file__).parent / "golden" / "export"
CAPTURE = os.environ.get("UIS_CAPTURE_EXPORT_GOLDENS") == "1"
PATHS = ["/export/ai-context", "/compass/markdown"]


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("export_golden"))


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=PATHS)


def stable_text(text: str) -> str:
    """The export without its wall-clock line; each run of table rows sorted (rows that tie on value come
    out in either order)."""
    text = re.sub(r"^Generated: .*$", "Generated: <now>", text, flags=re.M)
    out, run = [], []
    for line in text.split("\n") + [""]:
        if line.startswith("|"):
            run.append(line)
            continue
        out += run[:2] + sorted(run[2:]) if run else []
        run = []
        out.append(line)
    return "\n".join(out[:-1])


def strip_amounts_line(text: str) -> str:
    """The text without the T10.2 line, wherever the header places it."""
    return "\n".join(ln for ln in text.split("\n") if not ln.startswith(("Amounts in ", "金额单位：")))


def compass_stable(body: dict) -> dict:
    """Wall clock replaced; table rows that tie (several classes at 0.00%) sorted."""
    def table(text: str) -> str:
        head, rows = text.split("\n")[:2], text.split("\n")[2:]
        return "\n".join(head + sorted(rows))
    return {k: ("<now>" if k == "generated_at" else table(v) if k.endswith("_table") else v)
            for k, v in body.items() if k not in fx.ENVELOPE_KEYS}


def test_export_cny_text_matches_the_golden(client):
    resp = client.get("/export/ai-context")
    assert resp.status_code == 200
    text = stable_text(resp.content.decode("utf-8"))
    path = GOLDEN_DIR / "ai_context_cny.md"
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return
    assert strip_amounts_line(text).replace("\n\n\n", "\n\n") == \
        strip_amounts_line(path.read_text(encoding="utf-8")).replace("\n\n\n", "\n\n")


def test_compass_markdown_cny_body_matches_the_golden(client):
    resp = client.get("/compass/markdown")
    assert resp.status_code == 200
    body = compass_stable(resp.json())
    path = GOLDEN_DIR / "compass_markdown_cny.json"
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    assert body == json.loads(path.read_text(encoding="utf-8"))
