"""Ratio math and input checks: pure, exact ``Decimal``, no I/O (docs/api-specs/ratio-management.md A4, A5, F3).

The two-decimal percentage shown on a page is the one the verdict is made on: 6.00 % is ``hold``, 5.99 % is
``buy``. Verdicts and gaps are computed in CNY, so the display currency cannot change them. Only the gap is
converted, and then rounded down to a whole number of steps in the display currency.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Mapping, Optional, Tuple

ZERO, CENT, HUNDRED = Decimal("0"), Decimal("0.01"), Decimal("100")

MODE_UNSET, MODE_FIXED, MODE_LINKED = "unset", "fixed_amount", "linked_assets"
MODES = (MODE_UNSET, MODE_FIXED, MODE_LINKED)
FIXED_CURRENCIES = ("CNY", "USD")
MAX_GROUPS = 20
DEFAULT_ROUNDING_STEP = Decimal("100.00")
MAX_NOTES_CHARS, MAX_FUNDING_NOTE_CHARS, MAX_NAME_CHARS = 500, 200, 60
_MAX_AMOUNT = Decimal("1e15")      # fits DECIMAL(18,2)
_MAX_STEP = Decimal("1e9")         # fits DECIMAL(12,2)
_GROUP_KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")

BELOW_ROUNDING_STEP = "below_rounding_step"


class RatioRequestError(ValueError):
    """A request refused before anything is written. ``code`` is one of the spec's codes (A7)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class RatioValidationError(RatioRequestError):
    """Input the owner can correct (422)."""


class RatioConflictError(RatioRequestError):
    """The group key is taken (409)."""


class RatioNotFoundError(RatioRequestError):
    """No such group (404)."""


@dataclass(frozen=True)
class DenominatorSettings:
    mode: str = MODE_UNSET
    fixed_amount: Optional[Decimal] = None
    fixed_currency: Optional[str] = None
    linked_asset_ids: Tuple[str, ...] = ()
    notes: Optional[str] = None


@dataclass(frozen=True)
class RatioGroup:
    group_key: str
    name: str
    target_pct: Decimal
    buy_below_pct: Decimal
    sell_above_pct: Decimal
    name_cn: Optional[str] = None
    exception_low_pct: Optional[Decimal] = None
    exception_high_pct: Optional[Decimal] = None
    rounding_step: Decimal = DEFAULT_ROUNDING_STEP
    match_asset_ids: Tuple[str, ...] = ()
    match_classes: Tuple[str, ...] = ()
    funding_source_note: Optional[str] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class BandResult:
    """The verdict on one group. The defaults are those of an unknown share."""

    current_pct: Optional[Decimal] = None
    drift_from_target_pct: Optional[Decimal] = None
    status: str = "unknown"
    action_direction: str = "none"
    action_reason: Optional[str] = None
    action_target_pct: Optional[Decimal] = None
    raw_action_amount: Optional[Decimal] = None      # in the display currency, 2 decimals
    action_amount: Optional[Decimal] = None          # whole steps of the display currency
    requires_exception_review: bool = False


UNKNOWN_BAND = BandResult()


# ── Input checks ─────────────────────────────────────────────────────────────

def _number(value: Any, code: str, limit: Decimal) -> Decimal:
    """A finite JSON number of at most ``limit``, rounded to 2 decimals before anything is compared."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise RatioValidationError(code)
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise RatioValidationError(code) from exc
    if not number.is_finite() or abs(number) > limit:
        raise RatioValidationError(code)
    return number.quantize(CENT, rounding=ROUND_HALF_UP)


def _text(value: Any, limit: int, code: str) -> Optional[str]:
    """Trimmed text, None when blank."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise RatioValidationError(code)
    return value.strip() or None


def _references(value: Any, code: str) -> Tuple[str, ...]:
    """Trimmed, without blanks and repeats, in the order given."""
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise RatioValidationError(code)
    return tuple(dict.fromkeys(item.strip() for item in value if item.strip()))


def validate_denominator(raw: Mapping[str, Any]) -> DenominatorSettings:
    """Only the fields of the chosen mode are kept, so an old amount cannot come back with a later mode."""
    mode = raw.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        raise RatioValidationError("denominator_mode_invalid")
    amount, currency, linked = None, None, ()
    if mode == MODE_FIXED:
        amount = _number(raw.get("fixed_amount"), "denominator_amount_invalid", _MAX_AMOUNT)
        if amount <= 0:
            raise RatioValidationError("denominator_amount_invalid")
        currency = raw.get("fixed_currency")
        if not isinstance(currency, str) or currency not in FIXED_CURRENCIES:
            raise RatioValidationError("denominator_currency_invalid")
    elif mode == MODE_LINKED:
        linked = _references(raw.get("linked_asset_ids"), "denominator_assets_empty")
        if not linked:
            raise RatioValidationError("denominator_assets_empty")
    notes = _text(raw.get("notes"), MAX_NOTES_CHARS, "notes_too_long")
    return DenominatorSettings(mode, amount, currency, linked, notes)


def validate_group_key(value: Any) -> str:
    if not isinstance(value, str) or not _GROUP_KEY.fullmatch(value):
        raise RatioValidationError("ratio_group_key_invalid")
    return value


def _bands(raw: Mapping[str, Any]) -> Tuple[Decimal, Decimal, Decimal, Optional[Decimal], Optional[Decimal]]:
    code = "ratio_group_bands_invalid"
    target, buy, sell = (_number(raw.get(name), code, HUNDRED)
                         for name in ("target_pct", "buy_below_pct", "sell_above_pct"))
    low, high = (None if raw.get(name) is None else _number(raw.get(name), code, HUNDRED)
                 for name in ("exception_low_pct", "exception_high_pct"))
    ordered = ZERO < buy <= target <= sell <= HUNDRED and buy < sell
    if not ordered or (low is not None and not ZERO < low <= buy) or (high is not None and not sell <= high):
        raise RatioValidationError(code)
    return target, buy, sell, low, high


def validate_group(group_key: Any, raw: Mapping[str, Any]) -> RatioGroup:
    key = validate_group_key(group_key)
    name = _text(raw.get("name"), MAX_NAME_CHARS, "ratio_group_name_invalid")
    if name is None:
        raise RatioValidationError("ratio_group_name_invalid")
    name_cn = _text(raw.get("name_cn"), MAX_NAME_CHARS, "ratio_group_name_invalid")
    assets = _references(raw.get("match_asset_ids"), "ratio_group_match_empty")
    classes = _references(raw.get("match_classes"), "ratio_group_match_empty")
    if not assets and not classes:
        raise RatioValidationError("ratio_group_match_empty")
    target, buy, sell, low, high = _bands(raw)
    step = DEFAULT_ROUNDING_STEP
    if raw.get("rounding_step") is not None:
        step = _number(raw.get("rounding_step"), "ratio_group_rounding_invalid", _MAX_STEP)
        if step < CENT:
            raise RatioValidationError("ratio_group_rounding_invalid")
    return RatioGroup(
        group_key=key, name=name, name_cn=name_cn, target_pct=target, buy_below_pct=buy, sell_above_pct=sell,
        exception_low_pct=low, exception_high_pct=high, rounding_step=step, match_asset_ids=assets,
        match_classes=classes,
        funding_source_note=_text(raw.get("funding_source_note"), MAX_FUNDING_NOTE_CHARS, "notes_too_long"),
        notes=_text(raw.get("notes"), MAX_NOTES_CHARS, "notes_too_long"))


def check_group_limit(existing: int) -> None:
    """Before one more group is added."""
    if existing >= MAX_GROUPS:
        raise RatioValidationError("ratio_group_limit_reached")


# ── Math ─────────────────────────────────────────────────────────────────────

def share_of(part_cny: Decimal, denominator_cny: Decimal) -> Decimal:
    """Percent with 2 decimals, half up. The denominator must be positive: a share of nothing is unknown."""
    if denominator_cny <= 0:
        raise ValueError("a share needs a positive denominator")
    return (part_cny / denominator_cny * HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP)


def band_status(pct: Decimal, group: RatioGroup) -> str:
    """First match wins (F3 rule 5). A value on a line belongs to the calmer side."""
    if group.exception_low_pct is not None and pct < group.exception_low_pct:
        return "exception_low"
    if group.exception_high_pct is not None and pct > group.exception_high_pct:
        return "exception_high"
    if pct < group.buy_below_pct:
        return "buy"
    if pct > group.sell_above_pct:
        return "reduce"
    return "hold"


def floor_to_step(amount: Decimal, step: Decimal) -> Decimal:
    """Whole steps, exactly: 0.70 in steps of 0.10 is 0.70, where binary floats give 0.60."""
    return (amount // step) * step


def evaluate_band(group: RatioGroup, value_cny: Decimal, denominator_cny: Decimal,
                  cny_per_unit: Optional[Decimal]) -> BandResult:
    """``cny_per_unit`` is CNY per 1 unit of the display currency (1 in the CNY view, None when unknown)."""
    pct = share_of(value_cny, denominator_cny)
    status = band_status(pct, group)
    drift = pct - group.target_pct
    if status == "hold":
        return BandResult(current_pct=pct, drift_from_target_pct=drift, status=status)
    buying = status in ("buy", "exception_low")
    line = group.buy_below_pct if buying else group.sell_above_pct
    at_line = line / HUNDRED * denominator_cny
    gap_cny = max(ZERO, at_line - value_cny if buying else value_cny - at_line)
    direction, reason, raw, floored = ("buy" if buying else "reduce"), None, None, None
    if cny_per_unit is not None:
        raw = (gap_cny / cny_per_unit).quantize(CENT, rounding=ROUND_HALF_UP)
        floored = floor_to_step(raw, group.rounding_step)
        if floored == 0:
            direction, reason = "none", BELOW_ROUNDING_STEP
    return BandResult(current_pct=pct, drift_from_target_pct=drift, status=status, action_direction=direction,
                      action_reason=reason, action_target_pct=line, raw_action_amount=raw, action_amount=floored,
                      requires_exception_review=status.startswith("exception"))
