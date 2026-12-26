"""Currency exposure configuration (docs/api-specs/native-values.md A4; consumed by WS-3).

``config/fx_exposure.yaml`` says which holdings are USD or HKD exposure and where their native
amounts live: broker and RSU accounts (exact method) and workbook deposits and bonds stored as
CNY (estimate method), plus the CNY funds holding foreign assets that are shown but never split.
``cny_accounts`` (fx-effect.md A10.3) has the same shape and is CNY only: the exposure of a USD
reader (fund platform, gold, CNY balances); its estimate assets may omit ``native_column``.
A ``cny_accounts`` group with ``value: latest_constant`` (A10.14, the owner 2026-11-22: the insurance
policy) is an estimate held at its reader's latest holdings value, constant over the period.
The real file uses the owner's workbook column names and is not exported; the public tree loads
the persona twin ``config/fx_exposure.example.yaml`` through ``src.config._resolve_config_file``.

Validation never guesses: each failure is a WARNING plus an entry in ``problems``. A missing
file or group means the group is absent, and ``status(key)`` answers ``not_configured``.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

logger = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "config" / "fx_exposure.yaml"
SUPPORTED_CURRENCIES = ("USD", "HKD")
FS_READER, FS_MAPPING_KIND = "financial_summary", "fs_column"
LATEST_CONSTANT = "latest_constant"  # A10.14: value source of a constant-value estimate group


_LOGGED_PROBLEMS: Set[tuple] = set()


def _first_sighting(source_path: Optional[Path], code: str, group: Optional[str], detail: str) -> bool:
    """True the first time this problem is seen for this file version (path + mtime) in this process.

    Month loops call ``load_exposure`` once per month; the config does not change between them, so
    the same warning would repeat per month. The ``problems`` list is never deduped, only the log.
    """
    try:
        mtime = Path(source_path).stat().st_mtime_ns if source_path else None
    except OSError:
        mtime = None
    key = (str(source_path) if source_path else None, mtime, code, group, detail)
    if key in _LOGGED_PROBLEMS:
        return False
    _LOGGED_PROBLEMS.add(key)
    return True


def reset_logged_problems() -> None:
    """Forget which problems were logged (tests; a long-running process after a config fix)."""
    _LOGGED_PROBLEMS.clear()


@dataclass(frozen=True)
class ExposureAsset:
    asset_id: str
    cny_column: str     # workbook column holding the CNY value (mapped in reader_mappings)
    native_column: str  # workbook column holding the native amount


@dataclass(frozen=True)
class AccountGroup:
    key: str
    currency: str
    method: str  # "exact" (holdings + flows) or "estimate" (monthly balances only)
    holdings_sources: Tuple[str, ...] = ()
    flow_sources: Tuple[str, ...] = ()
    month_end_native_columns: Tuple[str, ...] = ()
    cash_asset_id: Optional[str] = None
    assets: Tuple[ExposureAsset, ...] = ()
    subtract_not_included: bool = False  # A10.4: the QDII funds inside the account are taken out
    value_source: Optional[str] = None   # A10.14: "latest_constant" = latest reader value, held constant


@dataclass(frozen=True)
class NotIncluded:
    sub_classes: Tuple[str, ...] = ()
    holdings_sources: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ExposureProblem:
    code: str  # invalid_file | invalid_group | missing_mapping | missing_column | duplicate_asset
    group: Optional[str]
    detail: str


@dataclass
class ExposureConfig:
    version: Optional[int] = None
    groups: Dict[str, AccountGroup] = field(default_factory=dict)
    cny_groups: Dict[str, AccountGroup] = field(default_factory=dict)  # cny_accounts (A10.3)
    not_included: NotIncluded = field(default_factory=NotIncluded)
    workbook_rate_columns: Dict[str, str] = field(default_factory=dict)
    workbook_rate_tolerance_pct: Optional[float] = None
    problems: List[ExposureProblem] = field(default_factory=list)
    source_path: Optional[Path] = None

    def group(self, key: str) -> Optional[AccountGroup]:
        return self.groups.get(key)

    def status(self, key: str) -> str:
        return "configured" if key in self.groups else "not_configured"

    def all_groups(self) -> List[AccountGroup]:
        """``accounts`` then ``cny_accounts``, in file order."""
        return [*self.groups.values(), *self.cny_groups.values()]

    def exposure_currency(self, asset_id: str, holdings_currency: Optional[str]) -> str:
        """A10.1: a workbook asset of an ``accounts`` estimate group has the group's currency
        (it is stored as CNY); every other position its ``holdings.currency``. Not-included
        funds have none: callers check them first."""
        for group in self.groups.values():
            if any(a.asset_id == asset_id for a in group.assets):
                return group.currency
        return str(holdings_currency or "CNY").upper()

    def _problem(self, code: str, group: Optional[str], detail: str) -> None:
        if _first_sighting(self.source_path, code, group, detail):
            logger.warning("fx_exposure: %s%s: %s", code, f" [{group}]" if group else "", detail)
        self.problems.append(ExposureProblem(code, group, detail))  # always recorded, only the log is deduped


def _strings(value: Any) -> Tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value if v is not None and str(v).strip())
    return (str(value),)


def _parse_group(cfg: ExposureConfig, key: str, raw: Any, cny: bool = False) -> Optional[AccountGroup]:
    if not isinstance(raw, dict):
        cfg._problem("invalid_group", key, "group is not a mapping")
        return None
    currency = str(raw.get("currency") or ("CNY" if cny else "")).upper()
    if cny and currency != "CNY":
        cfg._problem("invalid_group", key, f"cny_accounts accepts CNY only, not {currency}")
        return None
    if not cny and currency not in SUPPORTED_CURRENCIES:
        cfg._problem("invalid_group", key, f"currency {currency or '(none)'} is not USD or HKD")
        return None
    assets: List[ExposureAsset] = []
    for item in raw.get("assets") or []:
        fields = item if isinstance(item, dict) else {}
        values = [str(fields.get(k) or "").strip() for k in ("asset_id", "cny_column", "native_column")]
        if cny and values[0] and values[1] and not values[2]:
            values[2] = values[1]  # A10.3: a CNY balance's native amount is its CNY column
        if not all(values):
            cfg._problem("invalid_group", key, f"asset entry {item!r} needs asset_id, cny_column, native_column")
            continue
        assets.append(ExposureAsset(*values))
    holdings_sources = _strings(raw.get("holdings_sources"))
    if not assets and not holdings_sources:
        cfg._problem("invalid_group", key, "group has neither assets nor holdings_sources")
        return None
    value_source = str(raw["value"]).strip() if raw.get("value") is not None else None
    if value_source is not None:
        if not cny or value_source != LATEST_CONSTANT or assets or not holdings_sources:
            cfg._problem("invalid_group", key, f"value: {value_source} needs a cny_accounts group "
                         f"with holdings_sources and no assets, and the value {LATEST_CONSTANT}")
            return None
    return AccountGroup(
        key=key, currency=currency,
        method="estimate" if assets or value_source else "exact",
        holdings_sources=holdings_sources,
        flow_sources=_strings(raw.get("flow_sources")),
        month_end_native_columns=_strings(raw.get("month_end_native_columns")),
        cash_asset_id=(str(raw["cash_asset_id"]) if raw.get("cash_asset_id") else None),
        assets=tuple(assets),
        subtract_not_included=bool(raw.get("subtract_not_included")),
        value_source=value_source,
    )


def parse_exposure(raw: Any, source_path: Optional[Path] = None) -> ExposureConfig:
    """Typed config from a parsed YAML document (structural checks only, no DB)."""
    cfg = ExposureConfig(source_path=source_path)
    if raw is None:
        return cfg
    if not isinstance(raw, dict):
        cfg._problem("invalid_file", None, "top level is not a mapping")
        return cfg
    cfg.version = raw.get("version")
    accounts = raw.get("accounts") or {}
    if not isinstance(accounts, dict):
        cfg._problem("invalid_file", None, "accounts is not a mapping")
        accounts = {}
    for key, body in accounts.items():
        group = _parse_group(cfg, str(key), body)
        if group is not None:
            cfg.groups[group.key] = group
    cny_accounts = raw.get("cny_accounts") or {}
    if not isinstance(cny_accounts, dict):
        cfg._problem("invalid_file", None, "cny_accounts is not a mapping")
        cny_accounts = {}
    for key, body in cny_accounts.items():
        if str(key) in cfg.groups:
            cfg._problem("invalid_group", str(key), "the key is also an accounts group")
            continue
        group = _parse_group(cfg, str(key), body, cny=True)
        if group is not None:
            cfg.cny_groups[group.key] = group
    seen: Dict[str, str] = {}
    for group in cfg.all_groups():
        for asset in group.assets:
            if asset.asset_id in seen and seen[asset.asset_id] != group.key:
                cfg._problem("duplicate_asset", group.key,
                             f"{asset.asset_id} is also in group {seen[asset.asset_id]}")
            seen.setdefault(asset.asset_id, group.key)
    not_included = raw.get("not_included") or {}
    if isinstance(not_included, dict):
        cfg.not_included = NotIncluded(_strings(not_included.get("sub_classes")),
                                       _strings(not_included.get("holdings_sources")))
    rate_columns = raw.get("workbook_rate_columns") or {}
    if isinstance(rate_columns, dict):
        cfg.workbook_rate_columns = {str(k).upper(): str(v) for k, v in rate_columns.items() if v}
    tolerance = raw.get("workbook_rate_tolerance_pct")
    cfg.workbook_rate_tolerance_pct = float(tolerance) if tolerance is not None else None
    return cfg


def _payload_columns(db) -> Optional[Set[str]]:
    """Every key seen in any ``balance_sheet_monthly.payload``; None when unreadable."""
    try:
        rows = db.execute("SELECT payload FROM balance_sheet_monthly").fetchall()
    except Exception as exc:
        logger.warning("fx_exposure: balance_sheet_monthly not readable (%s)", type(exc).__name__)
        return None
    keys: Set[str] = set()
    for (payload,) in rows:
        data = json.loads(payload) if isinstance(payload, str) else payload
        if isinstance(data, dict):
            keys.update(str(k) for k in data)
    return keys


def _fs_column_assets(db) -> Optional[Dict[str, str]]:
    """Active financial_summary fs_column mappings: column -> asset_id; None when unreadable."""
    try:
        rows = db.execute(
            "SELECT map_key, map_value FROM reader_mappings WHERE reader_key = ? "
            "AND mapping_kind = ? AND status = 'active'", [FS_READER, FS_MAPPING_KIND],
        ).fetchall()
    except Exception as exc:
        logger.warning("fx_exposure: reader_mappings not readable (%s)", type(exc).__name__)
        return None
    mapped: Dict[str, str] = {}
    for column, value in rows:
        data = json.loads(value) if isinstance(value, str) else (value or {})
        if isinstance(data, dict) and data.get("asset_id"):
            mapped[str(column)] = str(data["asset_id"])
    return mapped


def validate_against_db(cfg: ExposureConfig, db) -> None:
    """Add a problem for every unmapped asset and every column absent from all payloads."""
    mapped = _fs_column_assets(db)
    columns = _payload_columns(db)
    for group in cfg.all_groups():
        for asset in group.assets:
            if mapped is not None and mapped.get(asset.cny_column) != asset.asset_id:
                cfg._problem("missing_mapping", group.key,
                             f"{asset.asset_id} is not the {FS_READER}/{FS_MAPPING_KIND} "
                             f"mapping of column {asset.cny_column}")
        if columns is None:
            continue
        needed = list(group.month_end_native_columns)
        for asset in group.assets:
            needed += [asset.cny_column, asset.native_column]
        for column in dict.fromkeys(needed):
            if column not in columns:
                cfg._problem("missing_column", group.key,
                             f"column {column} is in no balance_sheet_monthly payload")
    if columns is not None:
        for currency, column in cfg.workbook_rate_columns.items():
            if column not in columns:
                cfg._problem("missing_column", None,
                             f"{currency} rate column {column} is in no balance_sheet_monthly payload")


def load_exposure(db=None, path: Optional[Path] = None) -> ExposureConfig:
    """Load and validate the exposure config; never raises for a missing or bad file.

    ``path`` defaults to ``config/fx_exposure.yaml``, falling back to its ``.example`` twin.
    With ``db`` the mappings and payload columns are checked too (spec A4).
    """
    from src.config import _resolve_config_file  # noqa: PLC0415

    try:
        resolved = _resolve_config_file(Path(path) if path else DEFAULT_PATH)
    except FileNotFoundError as exc:
        logger.info("fx_exposure: no config (%s); every group is not_configured", exc)
        return ExposureConfig()
    try:
        raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        cfg = ExposureConfig(source_path=resolved)
        cfg._problem("invalid_file", None, f"{resolved.name}: {type(exc).__name__}: {exc}")
        return cfg
    cfg = parse_exposure(raw, resolved)
    if db is not None:
        validate_against_db(cfg, db)
    return cfg
