"""Tests for goal planning logic."""
import pytest
from datetime import date
from unittest.mock import MagicMock
from src.financial_analysis.goals import Goal, GoalType, GoalStatus


def test_goal_model():
    """Verify Goal model structure."""
    g = Goal(
        id=1,
        name="Retirement",
        target_amount=2000000.0,
        target_date=date(2040, 1, 1),
        current_amount=500000.0,
        monthly_contribution=5000.0,
        goal_type=GoalType.RETIREMENT,
        status=GoalStatus.ACTIVE,
    )
    assert g.name == "Retirement"
    assert g.months_remaining > 0


def test_calculate_goal_probability():
    """Calculate success probability using Monte Carlo."""
    from src.financial_analysis.goals import calculate_goal_probability

    from unittest.mock import patch
    
    # Mock Monte Carlo function instead of running full simulation
    with patch("src.financial_analysis.goals.run_monte_carlo") as mock_mc:
        mock_mc.return_value = {"goal_probability": 0.85}
        
        prob = calculate_goal_probability(
            current_amount=100000.0,
            target_amount=200000.0,
            years=10,
            monthly_contribution=1000.0,
            annual_return=0.07,
            annual_volatility=0.15,
        )
        
        assert prob == 0.85
        mock_mc.assert_called_once()


def test_create_goal_in_db():
    """Integration: create goal validation."""
    from src.financial_analysis.goals import create_goal
    from datetime import datetime as dt
    
    db = MagicMock()
    # Mock insert returning ID and created_at
    # The new SQL returns (id, created_at)
    db.execute.return_value.fetchone.return_value = (1, dt.now())
    
    goal_data = {
        "name": "New House",
        "target_amount": 500000.0,
        "target_date": "2030-01-01",
        "current_amount": 100000.0,
        "monthly_contribution": 2000.0,
        "goal_type": "major_purchase",
    }
    
    new_goal = create_goal(db, goal_data)
    assert new_goal.id == 1
    assert new_goal.name == "New House"
    assert new_goal.created_at is not None

def test_ensure_goals_table():
    """Verify table creation SQL is executed."""
    from src.financial_analysis.goals import ensure_goals_table
    db = MagicMock()
    ensure_goals_table(db)
    # Check that execute was called with CREATE TABLE and CREATE SEQUENCE
    assert db.execute.call_count >= 1
    call_args = db.execute.call_args[0][0]
    assert "CREATE TABLE IF NOT EXISTS goals" in call_args


def test_goal_validation_error():
    """Fail if target date is in the past."""
    from src.financial_analysis.goals import create_goal

    db = MagicMock()
    goal_data = {
        "name": "Past Goal",
        "target_amount": 100.0,
        "target_date": "2020-01-01",  # Past
        "current_amount": 0.0,
    }

    with pytest.raises(ValueError, match="Target date must be in the future"):
        create_goal(db, goal_data)


# ── target_currency (V218, goals-target-currency.md G1, G2, G9 items 2 and 5) ──

def _goals_db(tmp_path):
    from src.database.connector import DatabaseConnector
    from src.database.schema import initialize_schema

    conn = DatabaseConnector(str(tmp_path / "goals.duckdb"))
    initialize_schema(conn)
    return conn


def _new(conn, **extra):
    from src.financial_analysis.goals import create_goal

    return create_goal(conn, {"name": "Persona", "target_amount": 100000.0,
                              "target_date": "2040-01-01", "goal_type": "retirement", **extra})


def test_create_defaults_to_cny_and_stores_usd(tmp_path):
    from src.financial_analysis.goals import get_goal, list_goals

    conn = _goals_db(tmp_path)
    cny, usd = _new(conn), _new(conn, target_currency=" usd ")
    assert cny.target_currency == "CNY" and usd.target_currency == "USD"
    assert get_goal(conn, usd.id).target_currency == "USD"
    assert [g.target_currency for g in list_goals(conn)] == ["CNY", "USD"]


@pytest.mark.parametrize("bad", ["HKD", "EUR", "rmb"])
def test_create_refuses_any_other_currency(tmp_path, bad):
    from src.financial_analysis.goals import GoalCurrencyError

    conn = _goals_db(tmp_path)
    with pytest.raises(GoalCurrencyError, match="Goal currency must be CNY or USD"):
        _new(conn, target_currency=bad)
    assert conn.execute("SELECT COUNT(*) FROM goals").fetchone()[0] == 0


def test_currency_change_needs_the_amount(tmp_path):
    from src.financial_analysis.goals import GoalCurrencyError, get_goal, update_goal

    conn = _goals_db(tmp_path)
    goal = _new(conn)
    with pytest.raises(GoalCurrencyError, match="needs its target amount"):
        update_goal(conn, goal.id, {"target_currency": "USD"})
    assert get_goal(conn, goal.id).target_currency == "CNY"  # nothing relabelled
    same = update_goal(conn, goal.id, {"target_currency": "cny", "name": "Renamed"})
    assert same.target_currency == "CNY" and same.name == "Renamed"
    moved = update_goal(conn, goal.id, {"target_currency": "USD", "target_amount": 15000.0})
    assert moved.target_currency == "USD" and moved.target_amount == 15000.0
    with pytest.raises(GoalCurrencyError, match="CNY or USD"):
        update_goal(conn, goal.id, {"target_currency": "HKD", "target_amount": 1.0})
    unchanged = update_goal(conn, goal.id, {"target_amount": 16000.0})  # currency not given: kept
    assert unchanged.target_currency == "USD"
