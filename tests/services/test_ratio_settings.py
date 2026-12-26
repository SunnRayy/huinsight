"""The ratio settings: what can be chosen, and saving them (ratio-management.md A3-A5). Temp databases only."""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.services import ratio_management as service
from src.services import ratio_store
from src.services.ratio_engine import RatioConflictError, RatioNotFoundError, RatioValidationError, validate_group
from tests.services import _ratio_fixture as rf
from tests.services._ratio_fixture import ALT, FIXED, METAL, add, configure, status


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(rf.build_db(tmp_path))) as conn:
        yield conn


def linked(*ids):
    return {"mode": "linked_assets", "linked_asset_ids": list(ids)}


def test_settings_before_anything_is_saved(db):
    add(db, "CASH_DEMO", "Cash Checking", 100, name="A Demo Cash")
    body = service.get_ratio_settings(db)
    assert body["denominator"] == {"mode": "unset", "fixed_amount": None, "fixed_currency": None, "linked_asset_ids": [],
                                   "notes": None, "updated_at": None}
    assert (body["groups"], body["max_groups"]) == ([], 20)
    assert body["candidate_assets"][0] == {"asset_id": "CASH_DEMO", "asset_name": "A Demo Cash", "asset_class": "Cash Checking",
                                           "asset_class_cn": "活期存款", "is_cash_like": True}
    ids = {a["asset_id"]: a["is_cash_like"] for a in body["candidate_assets"]}
    assert ids["DEMO_BOND"] is False and "Property_DEMO" not in ids
    classes = {c["name"]: c for c in body["candidate_classes"]}
    assert classes["Gold"] == {"name": "Gold", "name_cn": "黄金", "parent_name": "Commodity"}
    assert classes["Commodity"]["parent_name"] is None
    assert not {"Property", "Real Estate", "Insurance", "Insurance Products"} & set(classes)


def test_a_child_of_a_non_rebalanceable_class_is_no_candidate(db):
    db.execute("INSERT INTO taxonomy_classes (id, name, parent_id, level, is_rebalanceable) "
               "SELECT 903, 'Garage', id, 1, TRUE FROM taxonomy_classes WHERE name = 'Real Estate'")
    assert "Garage" not in {c["name"] for c in service.get_ratio_settings(db)["candidate_classes"]}


def test_the_denominator_is_one_row_that_is_replaced(db):
    saved = service.update_denominator_settings(db, FIXED)
    assert (saved["mode"], saved["fixed_amount"], saved["fixed_currency"], saved["notes"]) == ("fixed_amount", 100000.0, "CNY", "Reserve buffer")
    assert saved["updated_at"].endswith("+00:00")
    assert service.get_ratio_settings(db)["denominator"] == saved
    again = service.update_denominator_settings(db, linked("DEMO_BOND"))
    assert (again["mode"], again["fixed_amount"], again["linked_asset_ids"], again["notes"]) == ("linked_assets", None, ["DEMO_BOND"], None)
    assert db.execute("SELECT COUNT(*) FROM portfolio_denominator_settings").fetchone()[0] == 1
    with pytest.raises(RatioValidationError, match="denominator_mode_invalid"):
        service.update_denominator_settings(db, {"mode": "x"})
    assert service.get_ratio_settings(db)["denominator"] == again


def test_a_group_from_creation_to_deletion(db):
    first, second = service.create_ratio_group(db, METAL), service.create_ratio_group(db, ALT)
    assert (first["group_key"], first["sort_order"], second["sort_order"]) == ("metal_basket", 0, 1)
    assert service.get_ratio_settings(db)["groups"] == [first, second]
    with pytest.raises(RatioConflictError, match="ratio_group_exists"):
        service.create_ratio_group(db, {**METAL, "name": "Another"})
    changed = service.update_ratio_group(db, "metal_basket", {**METAL, "group_key": "other", "name": "Metals", "exception_low_pct": None})
    assert (changed["group_key"], changed["name"], changed["exception_low_pct"]) == ("metal_basket", "Metals", None)
    assert (changed["sort_order"], changed["created_at"]) == (0, first["created_at"])
    assert [g["group_key"] for g in service.get_ratio_settings(db)["groups"]] == ["metal_basket", "alt_sleeve"]
    assert service.delete_ratio_group(db, "metal_basket") == {"group_key": "metal_basket", "deleted": True}
    assert [g["group_key"] for g in service.get_ratio_settings(db)["groups"]] == ["alt_sleeve"]


def test_a_group_that_is_not_there(db):
    for call in (lambda: service.delete_ratio_group(db, "metal_basket"),
                 lambda: service.update_ratio_group(db, "metal_basket", METAL)):
        with pytest.raises(RatioNotFoundError, match="ratio_group_not_found"):
            call()
    assert service.get_ratio_settings(db)["groups"] == []


def test_the_twenty_first_group_is_refused(db):
    for n in range(20):
        service.create_ratio_group(db, {**METAL, "group_key": f"g{n}"})
    with pytest.raises(RatioValidationError, match="ratio_group_limit_reached"):
        service.create_ratio_group(db, {**METAL, "group_key": "g20"})
    with pytest.raises(RatioConflictError):                      # a taken key is the more useful answer
        service.create_ratio_group(db, {**METAL, "group_key": "g19"})
    assert service.update_ratio_group(db, "g19", METAL)["group_key"] == "g19"


def test_two_requests_for_one_key_at_the_same_moment(db):
    """The second passes the check before the first is stored: the primary key still answers 409."""
    group = validate_group("metal_basket", METAL)
    ratio_store.insert_group(db, group)
    with pytest.raises(RatioConflictError, match="ratio_group_exists"):
        ratio_store.insert_group(db, group)


def test_shares_of_assets_no_group_covers(db):
    configure(db, linked("DEMO_BOND"))
    shares = service.investable_asset_shares(db, status(db))
    assert set(shares) == {"DEMO_METAL_01", "DEMO_ALT_A", "DEMO_ALT_B", "DEMO_US_FUND"}
    assert shares["DEMO_METAL_01"] == 8.62 and sum(shares.values()) == pytest.approx(100, abs=0.02)
    configure(db, linked("DEMO_GONE"))
    assert service.investable_asset_shares(db, status(db)) == {}
    with pytest.raises(ValueError):
        service.investable_asset_shares(db, status(db, "USD"))


def test_load_classes_trims_and_deduplicates_trailing_whitespace(db):
    """Duplicate taxonomy rows differing only by trailing whitespace collapse to one clean class."""
    commodity_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Commodity'").fetchone()[0]
    existing = db.execute("SELECT name_cn FROM taxonomy_classes WHERE name = 'Other Commodity'").fetchone()
    if existing is None:
        db.execute(
            "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, sort_order, is_rebalanceable) "
            "VALUES (912, 'Other Commodity', '其他贵金属', ?, 1, 20, TRUE)",
            [commodity_id],
        )
        expected_cn = "其他贵金属"
    else:
        db.execute("UPDATE taxonomy_classes SET name_cn = '其他贵金属' WHERE name = 'Other Commodity'")
        expected_cn = "其他贵金属"
    # Insert trailing-space duplicate with earlier sort_order so exact-row preference is proven
    db.execute(
        "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, sort_order, is_rebalanceable) VALUES "
        "(911, 'Other Commodity ', '其他商品旧', ?, 1, 0, TRUE), "
        "(913, 'Silver ', '白银', ?, 1, 30, TRUE)",
        [commodity_id, commodity_id],
    )
    add(db, "DEMO_OTHER_CMD", "Other Commodity ", 15000, name="Sample Other Commodity")
    add(db, "DEMO_SILVER_01", "Silver ", 12000, name="Sample Silver Trust")

    settings = service.get_ratio_settings(db)
    candidates = settings["candidate_classes"]
    other_matches = [c for c in candidates if c["name"] == "Other Commodity"]
    assert other_matches == [{"name": "Other Commodity", "name_cn": expected_cn, "parent_name": "Commodity"}]
    assert not any(c["name"] != c["name"].strip() for c in candidates)
    assert {"name": "Silver", "name_cn": "白银", "parent_name": "Commodity"} in candidates

    configure(db, FIXED, groups=[
        {**METAL, "group_key": "other_cmd", "name": "Other Metals", "match_classes": ["Other Commodity"]},
        {**METAL, "group_key": "silver_sleeve", "name": "Silver Sleeve", "match_classes": ["Silver"]},
    ])
    result = status(db)
    by_key = {g["group_key"]: g for g in result["groups"]}
    assert by_key["other_cmd"]["invalid_match_references"] == []
    assert [a["asset_id"] for a in by_key["other_cmd"]["matched_assets"]] == ["DEMO_OTHER_CMD"]
    assert by_key["silver_sleeve"]["invalid_match_references"] == []
    assert [a["asset_id"] for a in by_key["silver_sleeve"]["matched_assets"]] == ["DEMO_SILVER_01"]


def test_trailing_space_non_rebalanceable_excluded_and_exact_top_level_parent_preserved(db):
    """Trailing-space non-rebalanceable classes cannot leak; exact top-level rows keep parent_name=None."""
    equity_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Equity'").fetchone()[0]
    # 1. Trailing-space non-rebalanceable parent + child must not appear in candidate_classes
    db.execute(
        "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, sort_order, is_rebalanceable) VALUES "
        "(921, 'Collectible ', '收藏品', NULL, 0, 90, FALSE), "
        "(922, 'Vintage Art', '艺术品', 921, 1, 91, TRUE)"
    )
    # 2. Trailing-space duplicate of top-level 'Commodity' placed under Equity with earlier sort_order
    db.execute(
        "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, sort_order, is_rebalanceable) VALUES "
        "(923, 'Commodity ', '商品旧', ?, 1, 0, TRUE)",
        [equity_id],
    )

    candidates = {c["name"]: c for c in service.get_ratio_settings(db)["candidate_classes"]}
    assert "Collectible" not in candidates
    assert "Vintage Art" not in candidates
    assert candidates["Commodity"]["parent_name"] is None
