"""Tests for the configured fallback rates (the live-rate converter class was deleted in Program DCY WS-7)."""
import pytest
from unittest.mock import patch

from src.data_manager.currency_converter import (
    get_default_rate,
    get_default_usd_cny_rate,
)


class TestGetDefaultRate:
    def test_fallback_rates_come_from_config(self):
        """The fallback is read from config, not a literal (fx-rate.md A5 row 3)."""
        with patch("src.config.load_config", return_value={
                "currency": {"fallback_rates": {"USD_CNY": 6.5, "HKD_CNY": 0.83}}}):
            assert get_default_rate("USDCNY") == pytest.approx(6.5)
            assert get_default_rate("HKDCNY") == pytest.approx(0.83)

    def test_last_resort_when_config_raises(self):
        with patch("src.config.load_config", side_effect=RuntimeError("no config file")):
            assert get_default_rate("USDCNY") == pytest.approx(7.0)
            assert get_default_rate("HKDCNY") == pytest.approx(0.9)

    def test_unknown_pair_raises(self):
        with pytest.raises(ValueError):
            get_default_rate("EURCNY")


class TestGetDefaultUsdCnyRate:
    """Program OSR WS-2 step 3 — the single settings-driven accessor that
    replaced six independent hardcoded 7.0 literals."""

    def test_reads_configured_rate(self):
        with patch(
            "src.config.load_config",
            return_value={"currency": {"fallback_rates": {"USD_CNY": 7.25}}},
        ):
            assert get_default_usd_cny_rate() == pytest.approx(7.25)

    def test_falls_back_to_7_0_when_key_absent(self):
        with patch("src.config.load_config", return_value={"currency": {}}):
            assert get_default_usd_cny_rate() == pytest.approx(7.0)

    def test_falls_back_to_7_0_when_config_missing_currency_section(self):
        with patch("src.config.load_config", return_value={}):
            assert get_default_usd_cny_rate() == pytest.approx(7.0)

    def test_falls_back_to_7_0_when_config_loading_raises(self):
        with patch("src.config.load_config", side_effect=RuntimeError("no config file")):
            assert get_default_usd_cny_rate() == pytest.approx(7.0)

    def test_matches_repo_settings_yaml_default(self):
        """Zero-behavior-change guard: the repo's own config/settings.yaml
        must still resolve to the historical 7.0 default (WS-2 step 3 must
        not silently change an existing deployment's sync)."""
        assert get_default_usd_cny_rate() == pytest.approx(7.0)
