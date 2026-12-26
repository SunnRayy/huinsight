-- V227: archive of stored closes that sync step P3.c_close_history corrects (BACKLOG B49 + B50).
-- Additive: one new table, no existing row touched. Written by src/market_data/close_history.py: one row per
-- code and day, the close before its first correction, so it cannot outgrow market_daily (AGENTS.md Rule 25).
-- Reversal: UPDATE market_daily SET close = a.old_close, data_source = a.old_data_source FROM
-- market_daily_close_archive a WHERE a.code = market_daily.code AND a.date = market_daily.date; remove the
-- sync_state key market_close_confirmed_v1; set the attribution_recompute_from hint so the months follow.
CREATE TABLE IF NOT EXISTS market_daily_close_archive (
    code VARCHAR(20) NOT NULL,
    date DATE NOT NULL,
    old_close DECIMAL(20,4),
    new_close DECIMAL(20,4),
    old_data_source VARCHAR(50),
    archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, date)
);
