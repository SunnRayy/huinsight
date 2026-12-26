"""ie_column (月度收支 column semantics, plan 2026-08-01 WS-A) validation, create and patch rules."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.api.routes._reader_mappings import facade
from src.database.connector import DatabaseConnector


def _validate_ie_column_value(
    value: Dict[str, Any],
) -> "tuple[str, Optional[str], str, Optional[str], Optional[dict]]":
    """Validate an ie_column map_value payload; return
    (role, bucket, currency, group, validates).

    The vocabulary lives in src.database.mapping_seeds (IE_ROLES /
    IE_ROLE_BUCKETS / IE_CURRENCIES / IE_GROUPS) — the same constants the V82
    seed and the ledger service use, so a value accepted here is always one
    src.services.ie_ledger understands.

    Guardrails (each one is a silent-failure this kind exists to prevent):
      - role='invested' REQUIRES a bucket. An invested column with no bucket
        would contribute to no destination and vanish out of gross_invested —
        precisely the bug WS-A removes.
      - bucket must be one the role can carry (a destination bucket for
        invested/redemption; 'inflow'/'outflow' for pass_through, naming which
        end of the round trip it is; nothing for
        income/expense/computed/reference/ignored). The short-lived
        'total_income' bucket was retired on 2026-08-01 with the Excel-aggregate
        design it belonged to (migration V84), and role='income' now carries no
        bucket at all, so it cannot be resurrected from the UI.
      - currency must be 'CNY' or 'USD', and a 'USD' column contributes to no
        total anywhere (the owner applies FX in Excel — see IEColumn).
    """
    f = facade()
    role = str(value.get("role", "") or "").strip()
    if role not in f.IE_ROLES:
        raise HTTPException(
            status_code=422,
            detail=f"value.role '{role}' is not an allowed ie_column role — allowed: {sorted(f.IE_ROLES)}",
        )

    raw_bucket = value.get("bucket")
    bucket: Optional[str] = None
    if raw_bucket is not None and str(raw_bucket).strip() != "":
        bucket = str(raw_bucket).strip()

    allowed_buckets = f.IE_ROLE_BUCKETS.get(role, frozenset())
    if bucket is not None and bucket not in allowed_buckets:
        raise HTTPException(
            status_code=422,
            detail=(
                f"value.bucket '{bucket}' is not valid for role '{role}' — allowed: "
                f"{sorted(allowed_buckets) or 'null only'}"
            ),
        )
    if role == "invested" and bucket is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "value.bucket is required for role 'invested' — an invested column with no "
                f"destination bucket would contribute to nothing. Allowed: {sorted(allowed_buckets)}"
            ),
        )

    currency = str(value.get("currency", "") or "").strip()
    if currency not in f.IE_CURRENCIES:
        raise HTTPException(
            status_code=422,
            detail=f"value.currency '{currency}' must be one of {sorted(f.IE_CURRENCIES)}",
        )
    validates = f._validate_ie_validates(value.get("validates"), role)
    group = f._validate_ie_group(value.get("group"), role)
    return role, bucket, currency, group, validates


def _validate_ie_validates(raw: Any, role: str) -> "Optional[dict]":
    """Validate a `validates` cross-check target: {"roles": [...], "groups": [...]}.

    Only a `computed` column may carry one — it declares which LEAF roles/groups
    that Excel aggregate should equal, so src.services.ie_ledger can warn when
    the owner's SUM range and Huinsight's derived total disagree. Declaring a new
    aggregate check is therefore a mapping edit, not a code change.
    """
    f = facade()
    if raw is None:
        return None
    if role != "computed":
        raise HTTPException(
            status_code=422,
            detail=(
                "value.validates is only valid on role 'computed' — it declares what an "
                "Excel aggregate column should equal"
            ),
        )
    if not isinstance(raw, dict) or not set(raw).issubset({"roles", "groups"}):
        raise HTTPException(
            status_code=422,
            detail='value.validates must be {"roles": [...], "groups": [...]} (either key optional)',
        )
    roles = [str(r) for r in (raw.get("roles") or [])]
    groups = [str(g).strip() for g in (raw.get("groups") or [])]
    bad_roles = [r for r in roles if r not in f.IE_ROLES]
    if bad_roles:
        raise HTTPException(
            status_code=422, detail=f"value.validates.roles {bad_roles} not in {sorted(f.IE_ROLES)}"
        )
    if any(not g for g in groups):
        raise HTTPException(status_code=422, detail="value.validates.groups must be non-empty strings")
    if not roles and not groups:
        raise HTTPException(
            status_code=422,
            detail="value.validates must name at least one role or group (an empty target checks nothing)",
        )
    return {"roles": roles, "groups": groups}


def _validate_ie_group(raw: Any, role: str) -> Optional[str]:
    """Validate a LEAF column's `group` tag (which Excel subtotal it belongs to).

    Non-empty; IE_GROUPS lists the tags in use today but the field is kept open
    so the owner can introduce a subtotal group from the UI — the cross-check is
    driven by whatever tags exist, never by column-name prefixes.
    """
    f = facade()
    if raw is None or str(raw).strip() == "":
        return None
    group = str(raw).strip()
    if role == "computed":
        raise HTTPException(
            status_code=422,
            detail=(
                "value.group is for LEAF columns — a 'computed' aggregate declares "
                "value.validates instead"
            ),
        )
    if group not in f.IE_GROUPS:
        f.logger.info("ie_column: new subtotal group %r (known: %s)", group, sorted(f.IE_GROUPS))
    return group


def _ie_column_json(
    role: str, bucket: Optional[str], currency: str, group: Optional[str], validates: Optional[dict]
) -> str:
    """Serialize an ie_column map_value, omitting the two optional
    cross-validation fields when unset (matching the V82 seed's shape)."""
    payload: Dict[str, Any] = {"role": role, "bucket": bucket, "currency": currency}
    if group is not None:
        payload["group"] = group
    if validates is not None:
        payload["validates"] = validates
    return json.dumps(payload, ensure_ascii=False)


def _prepare_ie_column_create(
    writable: DatabaseConnector, reader: str, expected_kind: str, map_key: str, value: Dict[str, Any]
) -> str:
    f = facade()
    role, bucket, currency, group, validates = f._validate_ie_column_value(value)
    merged = f.load_reader_mappings(writable, reader, expected_kind)
    if map_key.strip() in {str(k).strip() for k in merged}:
        raise HTTPException(
            status_code=422,
            detail=f"map_key '{map_key}' already has an active mapping for reader '{reader}'",
        )
    return f._ie_column_json(role, bucket, currency, group, validates)


def _apply_ie_column_patch(
    writable: DatabaseConnector, reader: str, row: tuple, old_value: dict, value: Dict[str, Any]
) -> dict:
    """Patch role/bucket/currency/group/validates on an ie_column row.

    No holdings/transactions reference guard applies (an ie_column mapping
    produces no asset_id — it only decides how a ledger column is summed), but
    the value vocabulary is re-checked against the FULL post-patch value, not
    just the changed field, so flipping `role` cannot leave behind a `bucket`,
    `group` or `validates` that the new role may not carry. Note
    `bucket: null` is a legitimate explicit value, so presence in the body —
    not truthiness — decides whether it is being changed.
    """
    f = facade()
    candidate = dict(old_value)
    for field in ("role", "bucket", "currency", "group", "validates"):
        if field in value:
            candidate[field] = value[field]
    role, bucket, currency, group, validates = f._validate_ie_column_value(candidate)
    return json.loads(f._ie_column_json(role, bucket, currency, group, validates))
