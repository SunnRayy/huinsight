# Personal Investment Analysis Context

Generated: <now>

### Data freshness by source

Quantities and balances are as of each source's holdings date; listed securities and funds are then revalued at the latest price date. Trades or balance changes after a source's holdings date are not included; ⚠ marks a source older than 31 days.

| Source | Holdings as of | Latest price | Latest transaction | Value | Assets |
|--------|----------------|--------------|--------------------|-------|--------|
| CN mutual funds | 2026-11-20 | from file | 2026-08-20 | ¥18,000 | 2 |
| Financial Summary (deposits, bonds, pension) | 2026-10-01 – 2026-11-20 ⚠ 50 days old | from file | — | ¥76,635 | 2 |
| IBKR | 2026-11-20 | from file | — | ¥6,600 | 1 |
| Schwab | 2026-11-20 | from file | 2026-10-05 | ¥79,200 | 2 |

---

## 1. Portfolio State

### 1.1 Current Holdings Overview

- Investable Assets: ¥180,435 (every figure in this context covers these; property and insurance are excluded)
- Liabilities (Financial Summary ≈ 2026-10-31): ¥358,329 (long-term ¥355,000, short-term ¥3,329)
- Net Worth (all assets incl. property and insurance, − liabilities): ¥122,105 — balance-sheet reference only; liabilities at the Financial Summary date

### 1.2 Investable Allocation vs Target

| Asset Class | Value | Current % | Target % | Drift | Status |
|-------------|-------|-----------|----------|-------|--------|
| Cash | ¥83,235 | 46.13% | 10.00% | 36.13% | Reduce |
| Equity | ¥90,600 | 50.21% | 55.00% | -4.79% | Increase |
| Intl Equity | ¥6,600 | 3.66% | N/A | N/A | No target |

### 1.3 Sub-Class Breakdown (Rebalanceable Assets Only)

| Top Class | Sub-Class | Value | Current % | Target % | Drift |
|-----------|-----------|-------|-----------|----------|-------|
| Cash | Cash Checking | ¥6,600 | 3.66% | 4.00% | -0.34% |
| Cash | Cash Deposit | ¥76,635 | 42.47% | 6.00% | 36.47% |
| Equity | CN Equity | ¥12,500 | 6.93% | 20.00% | -13.07% |
| Equity | US Equity | ¥78,100 | 43.28% | 27.00% | 16.28% |
| Intl Equity | Intl Equity | ¥6,600 | 3.66% | N/A | N/A |

### 1.4 Tier Allocation

| Tier | Value | Current % | Target % | Drift | Unrealized P&L | Assets |
|------|-------|-----------|----------|-------|----------------|--------|
| 第一梯队 (底仓/价值型) | ¥0 | 0.00% | 0.00% | 0.00% | ¥0 | 0 |
| 第三梯队 (交易/择时) | ¥0 | 0.00% | 0.00% | 0.00% | ¥0 | 0 |
| 第二梯队 (辅助/分散) | ¥0 | 0.00% | 0.00% | 0.00% | ¥0 | 0 |

## 2. Performance Metrics

### 2.1 Portfolio Performance Summary (investable assets)

| Metric | Investments | Notes |
|--------|-------------|-------|
| Cost Basis | ¥170,175 | Acquisition cost (FIFO) |
| Lifetime P&L | ¥13,980 | Unrealized + realized |
| Lifetime Return | 8.22% | Lifetime P&L / cost basis |
| Market Value | ¥180,435 | Property and insurance excluded |
| Realized Gains (incl. sold positions) | ¥3,720 | Closed-lot profits from transactions, including positions since sold |
| Unrealized P&L | ¥10,260 | Price-based gain (native gain at today's rate) of positions with a known cost (¥180,435); cash and balance-only bonds have no cost and are left out |
| Unrealized Return | 6.03% | Unrealized P&L / cost basis |

### 2.2 Asset Class Performance

| Asset Class | Market Value | Weight % | Unrealized P&L | Realized P&L (incl. sold) | Lifetime P&L | Lifetime Return % | Assets |
|-------------|--------------|----------|----------------|---------------------------|--------------|-------------------|--------|
| Cash | ¥83,235 | 46.13% | ¥0 | ¥0 | ¥0 | 0.00% | 3 |
| Equity | ¥90,600 | 50.21% | ¥9,600 | ¥3,720 | ¥13,320 | 16.44% | 3 |
| Intl Equity | ¥6,600 | 3.66% | ¥660 | ¥0 | ¥660 | 11.11% | 1 |

*Realized P&L here includes positions since sold. Section 4 shows realized P&L for current holdings only, so its class totals are lower.*
*P&L figures are in local-currency price terms: a USD asset's gain is its native gain converted at today's USD/CNY. The currency effect (exchange-rate moves on the money invested) is reported separately, in the Currency block of the AI context.*

### 2.3 Returns & Risk Metrics

Investment-account returns — fixed investment_accounts scope; CNY.
Includes Schwab, IBKR, TTFund, vested RSU, paper gold and their cash/receivables; excludes household cash, bank investments, pension, insurance and property.
Monthly values and some flow dates are approximate.
- TWR (Cumulative): 12.86% (estimated inputs; 2025-10-31 to 2026-10-31; candidate; method=monthly_modified_dietz).
- TWR (Annualized): 12.86% (estimated inputs; 2025-10-31 to 2026-10-31; candidate; method=monthly_modified_dietz).
- MWR (XIRR): 13.13% (estimated inputs; 2025-10-31 to 2026-10-31; candidate; method=dated_external_flow_xirr).
- XIRR solver: solved.
- Account Risk: estimated (scope: investment_accounts; sampling: monthly; 2025-10-31 to 2026-10-31)
- Total Return (Historical): 12.86%
- Volatility (Annualized): 9.42%
- Max Drawdown: -3.09%
- Sharpe Ratio: 1.02
- Sortino Ratio: 2.04
- Calmar Ratio: 4.17
- Data Points: 12 monthly returns

### 2.4 Money-Weighted Returns by Account, Class and Asset

XIRR from each asset's own buys, sells and dividends since its first purchase, ending at today's value; USD assets measured in USD. Account and class rows convert every USD flow at today's rate, so they leave out currency gains and losses. An asset counts only when its transactions explain its current quantity; "Covered" is the share of invested money that qualifies. Not comparable with the account-level TWR/XIRR in 2.3 (that one includes idle cash and counts only money moving into or out of the accounts). For positions held under a year the annualized figure swings widely — read it with the "Since" date.

| Account | XIRR | Covered |
|---------|------|---------|
| CN mutual funds | -0.43% | 100.00% |
| RSU | — | 0.00% |
| US brokerage (Schwab + IBKR) | 6.56% | 100.00% |

| Asset Class | XIRR | Covered |
|-------------|------|---------|
| Equity | 5.43% | 100.00% |
| Unclassified | — | 0.00% |

Current holdings:

| Asset | Account | Class | Since | XIRR |
|-------|---------|-------|-------|------|
| CN_FUND_1 | CN mutual funds | Equity | 2025-03-03 | -0.43% |
| US_STK_VTI | US brokerage (Schwab + IBKR) | Equity | 2025-03-03 | 5.71% |

Not measurable (history does not explain the holding): RSU_ACME (transactions give 19.00 shares, holding is 0.00)

Portfolio of all measurable positions: 5.43%.

## 3. Market Environment

### 3.0 Market Regime Summary

*Market regime data unavailable — run market data sync.*
*No market sentiment data available. Use the Market Sentiment page to refresh.*

## 4. Holdings Details

*Realized and Lifetime P&L in this section cover current holdings only; the Section 2 realized totals also include positions since sold. P&L figures are in local-currency price terms: a USD asset's gain is its native gain converted at today's USD/CNY. The currency effect (exchange-rate moves on the money invested) is reported separately, in the Currency block of the AI context.*

### Cash
*Market Value: ¥83,235 | Weight: 46.13% | Unrealized: ¥0 | Realized: ¥0 | Lifetime: ¥0 (—)*

| Name | Ticker | Sub-Class | Market Value | Cost Basis | Unrealized P&L | Unrealized % (on cost) | Realized P&L | Lifetime P&L | Lifetime Return % (on invested) | Weight % |
|------|--------|-----------|--------------|------------|----------------|------------------------|--------------|--------------|---------------------------------|----------|
| Cash Total | CASH_TOTAL | Cash | ¥83,235 | ¥83,235 | ¥0 | — | ¥0 | ¥0 | 0.00% | 46.13% |

### Equity
*Market Value: ¥90,600 | Weight: 50.21% | Unrealized: ¥9,600 | Realized: ¥2,400 | Lifetime: ¥12,000 (14.46% of invested)*

| Name | Ticker | Sub-Class | Market Value | Cost Basis | Unrealized P&L | Unrealized % (on cost) | Realized P&L | Lifetime P&L | Lifetime Return % (on invested) | Weight % |
|------|--------|-----------|--------------|------------|----------------|------------------------|--------------|--------------|---------------------------------|----------|
| CN_FUND_1 | CN_FUND_1 | CN Equity | ¥12,500 | ¥10,000 | ¥2,500 | 25.00% | ¥2,400 | ¥4,900 | 28.82% | 6.93% |
| CN_FUND_QDII | CN_FUND_QDII | US Equity | ¥5,500 | ¥5,000 | ¥500 | 10.00% | ¥0 | ¥500 | — | 3.05% |
| US_STK_VTI | US_STK_VTI | US Equity | ¥72,600 | ¥66,000 | ¥6,600 | 10.00% | ¥0 | ¥6,600 | 10.00% | 40.24% |

### Intl Equity
*Market Value: ¥6,600 | Weight: 3.66% | Unrealized: ¥660 | Realized: ¥0 | Lifetime: ¥660 (—)*

| Name | Ticker | Sub-Class | Market Value | Cost Basis | Unrealized P&L | Unrealized % (on cost) | Realized P&L | Lifetime P&L | Lifetime Return % (on invested) | Weight % |
|------|--------|-----------|--------------|------------|----------------|------------------------|--------------|--------------|---------------------------------|----------|
| US_STK_NONAT | US_STK_NONAT | Intl Equity | ¥6,600 | ¥5,940 | ¥660 | 11.11% | ¥0 | ¥660 | — | 3.66% |
