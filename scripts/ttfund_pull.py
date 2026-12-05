#!/usr/bin/env python3
"""Pull TTFund transactions with the ttskill CLI into a file the Returns page imports.

Runs ``ttskill invoke TRADE_QUERY --action trade_list`` (read-only) for fund + 投顾
+ 活期宝 (``tradeType=all``) and for 活期宝 alone, over an explicit date range, and
writes one ``huinsight.ttfund_cli_pull.v1`` JSON. Upload it on Data Sources,
in the TTFund row. Needs ``ttskill login`` first (QR scan, 30 days).

    .venv/bin/python scripts/ttfund_pull.py --start 2026-09-12 --end 2026-11-09 --out pull.json
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

TRADE_TYPES = ("all", "hqb")
PAGE_SIZE = 500


def _invoke(ttskill: str, trade_type: str, start: date, end: date) -> dict:
    body = {"body": {"tradeType": trade_type, "dateType": "7", "startDate": start.isoformat(),
                     "endDate": end.isoformat(), "busType": "0", "statu": "0", "pageSize": PAGE_SIZE}}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.json"
        proc = subprocess.run([ttskill, "invoke", "TRADE_QUERY", "--action", "trade_list",
                               "--body", json.dumps(body), "--output", str(out)],
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not out.is_file():
            raise SystemExit(f"ttskill failed for tradeType={trade_type}: {proc.stderr.strip()[-300:]}")
        result = json.loads(out.read_text())
    body = result.get("data", {}).get("raw_result", {}).get("body", {})
    if body.get("success") is not True:
        raise SystemExit(f"TRADE_QUERY error for tradeType={trade_type}: {body.get('firstError')}"
                         " (run `ttskill login` if the session expired)")
    trades = body.get("trade_list_result", {}).get("trades") or []
    if len(trades) >= PAGE_SIZE:
        raise SystemExit(f"{len(trades)} trades for tradeType={trade_type}: split the date range")
    return {"data": {"raw_result": {"body": body}}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.end < args.start or args.end > date.today():
        parser.error("--end must be on or after --start and not in the future")
    ttskill = shutil.which("ttskill") or str(Path.home() / ".local/bin/ttskill")
    responses = [{"trade_type": t, "result": _invoke(ttskill, t, args.start, args.end)} for t in TRADE_TYPES]
    payload = {
        "format": "huinsight.ttfund_cli_pull.v1",
        "pulled_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "query": {"start": args.start.isoformat(), "end": args.end.isoformat()},
        "tool": "ttskill TRADE_QUERY trade_list",
        "responses": responses,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    for r in responses:
        trades = r["result"]["data"]["raw_result"]["body"]["trade_list_result"].get("trades") or []
        print(f"tradeType={r['trade_type']}: {len(trades)} trades")
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
