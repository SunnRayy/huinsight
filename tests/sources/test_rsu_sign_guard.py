"""B35: a mis-signed RSU row must not reach holdings silently."""
import pandas as pd
import pytest

from src.sources.hooks.rsu import derive_rsu_holdings

pytestmark = pytest.mark.pipeline


def _tx(rows):
    return pd.DataFrame(
        [
            {"asset_id": "RSU_AMZN", "transaction_date": d, "transaction_type": t,
             "quantity": q, "price_usd": 100.0}
            for d, t, q in rows
        ]
    )


META = {"snapshot_date": "2026-12-01"}
GOOD = [("2026-01-01", "vest", 30.0), ("2026-01-02", "sell", -8.0), ("2026-02-01", "other", 0.0)]


def test_well_signed_ledger_unchanged():
    out = derive_rsu_holdings(_tx(GOOD), META)
    assert out.loc[0, "quantity"] == pytest.approx(22.0)


def test_positive_sell_is_refused_not_summed():
    bad = GOOD + [("2026-11-06", "sell", 6.25)]
    with pytest.raises(ValueError, match=r"2026-11-06 sell \(quantity positive\)"):
        derive_rsu_holdings(_tx(bad), META)


def test_negative_vest_is_refused():
    bad = GOOD + [("2026-05-01", "vest", -5.0)]
    with pytest.raises(ValueError, match=r"2026-05-01 vest \(quantity negative\)"):
        derive_rsu_holdings(_tx(bad), META)


def test_zero_blank_and_unknown_types_behave_as_before():
    rows = GOOD + [("2026-03-01", "sell", 0.0), ("2026-03-02", "other", 4.0)]
    df = _tx(rows)
    df.loc[len(df)] = ["RSU_AMZN", "2026-03-03", "vest", None, 100.0]
    out = derive_rsu_holdings(df, META)
    assert out.loc[0, "quantity"] == pytest.approx(26.0)
