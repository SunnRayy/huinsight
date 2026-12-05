# Huinsight Bilingual Glossary — English ↔ 简体中文

The canonical term list for the Huinsight interface. Roughly 2,500 user-visible strings are being
translated by several people and several agent sessions working in parallel; without one
authority, "cost basis" becomes 成本价 on one page, 持仓成本 on another and 成本基础 on a
third, and the product stops sounding like one product.

**If a term is in this file, use exactly what is in this file.** If it is not, add it here in
the same commit that first uses it.

Program BIL · see `docs/decisions/ADR-028-bilingual-ui-i18n-foundation.md` for the decisions
behind this vocabulary.

---

## The governing principle

> **UI vocabulary must match the vocabulary in the owner's own workbook and data — not a
> dictionary translation.**

Huinsight was built for a Chinese household whose Financial Summary workbook is already in Chinese,
whose funds are Chinese and whose banks are Chinese. The data model keys on that workbook's
column headers. So when a term already exists somewhere in the product — a tier name, a
taxonomy class, a spreadsheet column, a prompt — **that spelling wins over a better-sounding
translation.**

Two owner rulings show what this means in practice:

- **Tier → 梯队**, not the more natural-sounding 层级, because `asset_tiers.name` already reads
  `第一梯队 (底仓/价值型)`. A UI saying 层级 while the data says 梯队 is two vocabularies for
  one concept.
- **Illiquid / non-rebalanceable → 固定资产**, because that is the owner's word for property
  and insurance — and it is literally in his data (`固定资产_房产_阳光花园`). "非流动资产" is more
  precise and would still be wrong.

When in doubt, grep the product before reaching for a dictionary:
`src/database/schema.sql`, `src/services/ai_advisor/prompts.py`, `src/database/mapping_seeds.py`,
`ux-command-center/pages/Valuation.tsx`, and the `asset_tiers` / `risk_profiles` /
`taxonomy_classes` tables.

---

## ⚠ Never translate: source-language passthrough

A source system's own text is that system's record, not this app's copy. Reader-supplied
description, memo and reason fields are rendered **verbatim in whatever language the source
wrote them**, on every locale.

The case that keeps getting reported as an i18n bug: the Decision Hub timeline shows
`Reason: 季度分红发放` on a CN-fund dividend entry while the surrounding UI is English, and the
IBKR trades above it read `IBKR trade IEFA`. Both are correct — each is the language its source
used. The string is a `交易原因` column value from the CN-fund transaction sheet (see
`_CN_FUND_MEMO_POOL` in `tools/demo_data/generate.py` for the demo equivalents), and routing it
through i18n would translate someone else's bank statement.

The test for whether a Chinese string on an English screen is a defect: **did this application
generate it?** App-generated labels, statuses and headings must be localised. Values that arrived
from a reader must not be.

## ⚠ Never translate: data-matching keys

`src/database/mapping_seeds.py`, `config/reference_sheet.example.yaml` (the
real reference_sheet.yaml you create from it is gitignored) and
`seeds/*/reader_mappings/*`
contain Chinese strings such as:

```
投资资产_股票基金_美股基金_IBKR
收入_主动收入_RSU
固定资产_房产_阳光花园
非必要开支_旅行出游
```

**These are not display strings. They are match keys against the real column headers in the
user's Excel workbook.** Editing one — even to "fix" a typo like `Schawab`, which is
deliberately preserved in `投资理财_股票基金_Schawab` — silently breaks ingestion for that
column. The reader stops matching, the value drops out of the pipeline, and nothing errors.

The same applies in reverse: these strings must never be *added to* a translation catalog.
They are data. If one of them needs to appear in the UI, map it to a catalog key at the
display layer and leave the seed untouched.

Related: reader mappings are DB-backed and UI-managed (ADR-023). Never add a mapping in code.

---

## Conventions

### 你, not 您

**Use 你 throughout.** Justification is precedent, not preference: the AI advisor's persona
prompts, which the owner has been reading for months, already address him as 你
(`你将扮演用户的私人投资策略官`, `你的核心身份是一位资深的价值投资策略师`). Huinsight is a
self-hosted single-user dashboard — 您 would make the tool address its own owner like a bank
form. Switching register mid-product is worse than either choice.

Best of all, address no one. `保存` beats `你可以保存`. Most UI strings are labels, not
sentences, and Chinese UI convention drops the pronoun entirely.

### English that stays English

Do **not** translate:

| Category | Examples |
|---|---|
| Product & module names | `Huinsight`, `WealthOS`, `Compass`, `North Star`, `Decision Hub` |
| Brokers, banks, vendors | `Schwab`, `IBKR`, `GuruFocus`, `FactSet`, `DuckDB` |
| Tickers & currency codes | `GOOGL`, `SGOV`, `3033.HK`, `CNY`, `USD` |
| Established finance acronyms | `TWR`, `XIRR`, `FIFO`, `RSU`, `ETF`, `PE`, `PE-TTM`, `QDII` |
| Reader / source keys | `schwab`, `ibkr_flex`, `cn_fund`, `financial_summary` |

Gloss an acronym on **first use per page**, then use it bare: `XIRR（资金加权收益率）` →
thereafter `XIRR`. Do not gloss it in a table header — there is no room, and the column is
already labelled by its neighbours.

`P&L` is the exception: it is translated (盈亏), because 盈亏 is the ordinary Chinese word and
"P&L" is not ordinary English.

### Punctuation

- Chinese prose takes **full-width** punctuation: `，。、；：？！（）「」` — and **no space**
  around it. `信号基于研究参考阈值（GuruFocus / FactSet / 东吴证券）。`
- Latin runs, code, tickers, file paths and numbers keep **half-width** punctuation:
  `3033.HK`, `data/unified.duckdb`, `(17-21×)`.
- A separator between two Latin items stays half-width even inside Chinese prose:
  `GuruFocus / FactSet`.
- Use `·` (U+00B7) as the inline separator Huinsight already uses everywhere:
  `无持仓数据 · 点击「刷新数据」加载`.
- Quote UI affordances with `「」`, matching existing copy (`点击「刷新数据」`).
- **Exception, and it is data not prose**: `asset_tiers.name` uses half-width parens with a
  leading space — `第一梯队 (底仓/价值型)`. Render it exactly as stored. Do not "fix" it.

No space between Chinese and adjacent Latin/digits — Chinese typography does not use one, and
inserting it makes catalog values diff-noisy against the data they mirror.

### Numbers, currency and units

- Always Arabic numerals, half-width. Never 一百二十.
- Currency symbol prefixes the number with no space: `¥1,234`, `$1,234`.
- **Compact magnitudes are locale-derived, not translated.** `zh-CN` gets 万/亿, `en` gets
  K/M/B, from the same `Intl.NumberFormat(locale, {notation:'compact'})` call in
  `ux-command-center/src/utils/formatMoney.ts`. Never hand-write `万` into a catalog value,
  and never hand-roll a divide-by-1e4.
- Percentages: half-width `%`, no space — `+5.5%`, `−2.3%`.
- Dates go through `formatDate()` in the same module. Never pin a locale at a call site.
- Counts and units follow the number: `3 项失败`, `12 个资产`, `30 天`.

### Length

Chinese runs roughly 30% shorter than English. The failure mode is therefore **English
overflowing a container sized while reviewing Chinese** — check both directions when you
review a page, not just the Chinese one.

---

## Core financial terms

All five open terminology questions were resolved by the owner on 2026-08-22 and are now binding.
Any NEW term you are unsure of: add the row, mark it **⚠ needs owner ruling**, use it consistently, and
report it. Terms so marked are proposals — they are open and
The owner's answer overrides.

| English | 简体中文 | Notes |
|---|---|---|
| Holdings | 持仓 | The set of positions. Evidenced in `Valuation.tsx` (`无持仓数据`) and in `prompts.py` (`持仓分析与风险预警`). |
| Position | 持仓 / 仓位 | 持仓 for the thing held; **仓位** when the meaning is size or weight (`prompts.py`: `仓位和执行质量`). Do not use 仓位 for a row in the holdings table. |
| Cost basis | 持仓成本 | Short form 成本 in narrow columns. Huinsight computes **FIFO remaining** cost, not total-cost-of-all-buys — see the PIS `Cost_Price_Unit` trap in `AGENTS.md`. |
| Market value | 市值 | All stored values are CNY; the ¥/$ shown is a display conversion. |
| Unrealized P&L | 浮动盈亏 | **Owner ruling 2026-08-22** — the broker idiom, not 未实现盈亏. |
| Realized P&L | 已实现盈亏 | Partner of 浮动盈亏 above. Derived from the owner's ruling on the pair; conventional counterpart in the same idiom. |
| Net worth | 净资产 | Nets liabilities (the Balance Sheet report is the authority). Not 总资产, which is assets before liabilities. |
| Total assets | 总资产 | |
| Liabilities | 负债 | |
| Allocation | 资产配置 | Short form 配置. Owner ruling: **Compass Report → 资产配置报告**, and the **English is renamed to "Allocation Report"** to match (2026-08-22). |
| Target allocation | 目标配置 | |
| Drift | 偏离 | `prompts.py`: `明确识别资产偏离`. |
| Rebalance | 再平衡 | `prompts.py`: `再平衡纪律`, `再平衡需求`. |
| Non-rebalanceable / illiquid | 固定资产 | **Owner ruling.** His term for property + insurance; it is in his data (`固定资产_房产_阳光花园`). Not 非流动资产. |
| Drawdown | 回撤 | Max drawdown → 最大回撤. |
| Volatility | 波动率 | |
| Attribution | 业绩归因 | **Owner ruling 2026-08-22.** Monthly Attribution → 月度归因. |
| Contribution (attribution) | 贡献度 | A share of the total return. **Never 投入.** |
| Contribution (cash in) | 资金投入 | Money moved into the portfolio (Investment Contributions, ADR-025). **Never 贡献** — English overloads this word and Chinese must not. |
| Redemption | 赎回 | Fund/理财 money coming back out. The test for whether a ledger entry is a redemption: was this money ever in a 投资理财 column. |
| Liquidation | 清仓 | A position taken fully to zero. |
| Deposit | 存款 | 活期存款 / 定期存款 per the taxonomy. |
| Buy / Sell / Hold | 买入 / 卖出 / 持有 | Exactly as in `prompts.py`. |
| Transaction | 交易 | A trade row. Cash movements are 资金流水. |
| TWR | 时间加权收益率（TWR） | Gloss once per page, then `TWR`. |
| XIRR | XIRR | Gloss once as `XIRR（资金加权收益率）`. Keep the acronym — Chinese finance writing does. |
| Return | 收益率 | A rate. A money amount is 收益, not 收益率. |
| Cost | 成本 | |
| Benchmark | 基准 | |
| Concentration | 集中度 | `prompts.py`: `集中度控制`. |
| Margin of safety | 安全边际 | From the persona prompt — do not re-translate. |
| Circle of competence | 能力圈 | Same. |
| Watchlist | 观察列表 | Evidenced in `Valuation.tsx`. |
| Valuation | 估值 | Current valuation → 当前估值. |
| Valuation percentile | 历史百分位 | **历史%位** in narrow table headers — that is the existing column label in `Valuation.tsx`. A specific bucket reads `第N分位`. |
| Signal | 信号 | |
| Fair-value band | 合理区 | `Valuation.tsx`: `合理区 (17-21×)`. |
| Accumulating (insufficient history) | 积累中 | Existing copy: `积累中 · 3d`. |
| Tracked indexes | 跟踪指数 | |
| Currency effect | 汇率影响 | Program DCY (fx-effect.md): the part of a change caused by exchange-rate moves. Ruled by the owner 2026-11-20. |
| Price effect | 价格影响 | The part of a change caused by price moves, at today's rate. Ruled by the owner 2026-11-20. |
| Total including currency | 含汇率合计 | `total_including_fx`: P&L plus the currency effect. Ruled by the owner 2026-11-20. Used only for `total_including_fx`, never for the fx-effect `total_change` (fx-effect.md A9.16). |
| Price effect (brokers and RSU) | 价格影响（券商与 RSU） | Performance › Currency effect headline: the total price effect covers the exact groups only (`price_scope`, fx-effect.md A9.16). **⚠ needs owner ruling** |
| Change in CNY | 人民币计变动 | By-account column for the fx-effect `total_change` (price + currency effect); "—" on estimate rows (fx-effect.md A9.16). **⚠ needs owner ruling** |
| Monthly balances only: a price move cannot be separated from money paid in or out | 仅有月末余额：无法区分价格变动与资金存取 | Reason `balance_only` beside the "—" price effect of an estimate row (fx-effect.md A9.16). **⚠ needs owner ruling** |
| US brokerage accounts | 美元券商账户 | Currency-effect account group `us_brokers` (`/performance/fx-effect`, Program DCY). **⚠ needs owner ruling** |
| USD deposits / USD bonds | 美元存款 / 美元债券 | Currency-effect groups `usd_deposits`, `usd_bonds`; the workbook's own column words (`美元存款_…`, `投资资产_美元债券_…`). **⚠ needs owner ruling** |
| HKD deposit | HKD存款 | Group `hkd_deposit`; the workbook column reads `HKD存款_…`, so not 港币存款. **⚠ needs owner ruling** |
| USD cash and unassigned / RSU unassigned | 美元现金及未分配 / RSU 未分配 | The remainder row of the asset-level currency effect (account effect − Σ asset effects). **⚠ needs owner ruling** |
| FX rate missing | 汇率缺失 | Monthly Attribution dq reason `fx_rate_missing`: a foreign-currency transaction has no dated rate, so its value stays in the residual (fx-effect.md A7). **⚠ needs owner ruling** |
| This month / Year to date / 1 year / All time / Since last sync | 本月 / 今年以来 / 近1年 / 全部 / 自上次同步 | Currency-effect period chips (fx-effect.md B). **⚠ needs owner ruling** |
| Rate unavailable / Value in USD unknown | 汇率暂缺 / 美元金额未知 | The USD toggle when `/market/fx-rate` has no rate; there is no default rate. **⚠ needs owner ruling** |
| Estimate (monthly balances) | 估算（按月末余额） | Method of the deposit, bond and HKD groups: no dated flows, only month-end balances. **⚠ needs owner ruling** |
| Exact / Exact and estimate | 精确 / 精确与估算 | `method` exact / mixed beside a currency effect. **⚠ needs owner ruling** |
| Not included: CNY funds holding foreign assets (QDII) | 未计入：持有境外资产的人民币基金（QDII） | The QDII line under the currency effect. **⚠ needs owner ruling** |
| Partial: {groups} | 部分：{groups} | A total whose effect is unknown for some account groups. **⚠ needs owner ruling** |
| not separated | 未拆分 | Monthly Attribution `fx_effect` NULL: the Price column holds the combined price and currency term. **⚠ needs owner ruling** |
| live / official (rate) | 实时 / 官方 | Rate source tag on the dashboard rate strip (`live:*` / `FRED:*`). **⚠ needs owner ruling** |
| Workbook rate | 工作簿汇率 | The workbook's `USD Rate`, shown only as a reference against the stored rate. **⚠ needs owner ruling** |
| CNY funds / Gold (CNY) / CNY balances | 人民币基金 / 黄金（人民币） / 人民币余额 | Currency-effect groups `cn_funds`, `gold`, `cny_balances` of a USD reader (fx-effect.md A10.3). **⚠ needs owner ruling** |
| Fund platform cash and unassigned / Gold unassigned | 基金平台现金及未分配 / 黄金未分配 | Remainder rows `cn_funds:unassigned`, `gold:unassigned` of the asset-level currency effect in the USD view (A10.3). **⚠ needs owner ruling** |
| The account held assets before its first recorded money in, so All time cannot start at zero | 该账户在首笔记录的资金转入之前已有持仓，「全部」区间无法从零开始 | Reason `start_before_history` (A10.3). **⚠ needs owner ruling** |
| The CNY funds holding foreign assets (QDII) inside this account cannot be separated for this period | 该账户内持有境外资产的人民币基金（QDII）在此区间无法拆分 | Reason `not_included_unseparable` (A10.4). **⚠ needs owner ruling** |
| The check against the lifetime FX line is available in CNY only. | 与累计汇率项的核对仅在人民币视图中提供。 | Problem `reconciliation_cny_only` (A10.6). **⚠ needs owner ruling** |
| A holding in another currency belongs to no configured group. | 有一项其他币种的持仓未归入任何已配置的账户组。 | Problem `unassigned_exposure` (A10.8). **⚠ needs owner ruling** |
| Insurance (CNY) | 保险（人民币） | Currency-effect group `insurance` of a USD reader: the policy's latest value held constant (fx-effect.md A10.14). **⚠ needs owner ruling** |
| Estimate (latest value held constant) | 估算（按最新价值保持不变） | Method label of a row with `price_reason` `constant_value` (A10.14). **⚠ needs owner ruling** |
| Estimate at the latest value, held constant over the period: no price effect is separated | 按最新价值在区间内保持不变估算：不单独拆分价格影响 | Reason `constant_value` (A10.14). **⚠ needs owner ruling** |
| Money in and the opening value at each date's rate instead of today's | 资金流入和期初值按当日汇率而非今日汇率 | Lifetime-bridge line `fx` (`overview.bridge.lines.fx`): Σ `fx_flows` + `fx_opening`, the same words in the CNY and USD views (returns-in-usd.md A7.2–A7.3, WS-5c-3). Replaces "USD money in at today's rate instead of each flow's own date rate" / 「美元投入按今日汇率而非各笔资金当日汇率计算」. **⚠ needs owner ruling** |
| Amounts in {currency}; USD/CNY {rate} | 金额单位：{currency}；美元兑人民币 {rate} | First line of the AI context (text-outputs-currency.md T10.2, WS-5e 5e-4): the served currency (USD 美元 / CNY 人民币) and today's rate. **⚠ needs owner ruling** |
| Trade prices and trade amounts are in each asset's own currency. | 交易价格和交易金额为各资产本身的币种。 | Second sentence of the same line (T10.2). **⚠ needs owner ruling** |
| stored (rate basis) | 已存 | Rate basis `stored` in the AI-context amounts line: `6.6000 (2026-11-20, stored)` / `6.6000（2026-11-20，已存）`. **⚠ needs owner ruling** |
| stale (rate basis) | 已过期 | Rate basis `stale` (newest stored rate older than 5 days) in the same line. **⚠ needs owner ruling** |
| configured rate, not a market rate | 配置汇率，非市场汇率 | Rate basis `config_fallback` (CNY view only, no stored rate; no date) in the same line (T10.2). **⚠ needs owner ruling** |
| in USD terms | 按美元口径 | Account-returns line of the AI context in a USD view (`…; in USD terms.`); the line itself is English-only prompt scaffolding, so the Chinese is for the UI note only. **⚠ needs owner ruling** |
| unknown (reason) | 未知（reason） | A figure the context cannot give, with its reason code kept as written (`missing_native`, `missing_rate`, …); never `$0` / `¥0` (T10.3). Same wording as the Currency block. **⚠ needs owner ruling** |
| CNY / USD (currency name) | 人民币 / 美元 | `common:money.currencyName.*`, the `{{currency}}` parameter of the frontend money strings (use-money.md U7.1; the `{{symbol}}` stays ¥ / $). **⚠ needs owner ruling** |
| in {{currency}} terms | 按{{currency}}计 | `common:money.inTerms`: label on a percentage that depends on the currency (USD view only, O3). Differs from the AI-context row "in USD terms" (按美元口径) above: one wording is wanted. **⚠ needs owner ruling** |
| Amounts in {{currency}} | 金额单位：{{currency}} | Dashboard rate strip chip; replaces "Displaying in USD (approx)" / "All portfolio values shown in CNY" (use-money.md U6.4). **⚠ needs owner ruling** |
| Shown in CNY: {{reason}} | 以人民币显示：{{reason}} | `common:money.servedCny`: a block that asked for USD and got CNY (U6.3). **⚠ needs owner ruling** |
| not yet available in USD | 暂不支持美元 | `common:money.endpointNotConverted`, the reason after "Shown in CNY:". **⚠ needs owner ruling** |
| Stored at sync, in CNY / Audit pages show the stored CNY values | 同步时存储，人民币 / 审计页面显示存储的人民币数值 | `common:money.storedAtSync`, `auditStoredCny`: notes on stored records that stay CNY (U6.2). **⚠ needs owner ruling** |
| Written in {{currency}} | 以{{currency}}撰写 | `common:money.writtenIn`: a Brief, review or analysis states the currency it was written in (U6.4; group 4b). **⚠ needs owner ruling** |
| Cost as typed (CNY) · {{amount}} at the rate of {{date}} | 录入金额（人民币）· 按{{date}}汇率折合{{amount}} | `common:money.costAsTyped`: tooltip of a mistake's estimated cost in the USD view (U6.4). **⚠ needs owner ruling** |
| Could not change the currency. Try again. | 无法切换币种，请重试。 | `common:money.switchFailed`: the PUT of the reporting currency failed; the choice is unchanged. **⚠ needs owner ruling** |
| {{count}} month(s) unknown in {{currency}} | {{count}} 个月数值未知（{{currency}}） | Net Worth Trend note when the history route leaves months out (`X-History-Points-Unknown`, U8). **⚠ needs owner ruling** |
| {{target}}-month target | {{target}} 个月目标 | Emergency-fund card line while months of cash is unknown ("—"), instead of "0% of a 6-month target". **⚠ needs owner ruling** |
| No exchange rate is stored for this date. | 该日期没有已存储的汇率。 | Unknown-value tooltip `common:money.unknown.missing_rate` (use-money.md U5.2). **⚠ needs owner ruling** |
| The amount in the asset's own currency is not stored. | 未存储该资产的原币金额。 | `unknown.missing_native`. **⚠ needs owner ruling** |
| No USD/CNY rate is stored, so amounts are shown in CNY. | 未存储美元兑人民币汇率，金额以人民币显示。 | `unknown.rate_unavailable` (also a block note). **⚠ needs owner ruling** |
| This figure could not be computed. / Not yet computed in this currency. | 该数值无法计算。 / 尚未按该币种计算。 | `unknown.computation_failed`, `unknown.not_computed`. **⚠ needs owner ruling** |
| A workbook column in another currency has no matching column to convert from. | 工作簿中一列其他币种数据没有可用于折算的对应列。 | `unknown.foreign_column_unpaired`. **⚠ needs owner ruling** |
| A ledger line in another currency has no matching line to convert from. | 一条其他币种的账目没有可用于折算的对应条目。 | `unknown.ledger_sibling_unpaired`. **⚠ needs owner ruling** |
| The workbook snapshot has no date, so no rate applies. | 工作簿快照没有日期，无法确定汇率。 | `unknown.no_snapshot_date`. **⚠ needs owner ruling** |
| A workbook total or ratio column; it is not converted. | 工作簿合计或比率列，不做折算。 | `unknown.column_not_converted`. **⚠ needs owner ruling** |
| Two figures came back in different currencies. Reload the page. | 两个数值的币种不一致，请刷新页面。 | `unknown.currency_mismatch`: arithmetic across two responses refused (U1.2). **⚠ needs owner ruling** |
| Value unknown. | 数值未知。 | `unknown.generic`, the fallback tooltip of a "—" money figure. **⚠ needs owner ruling** |
| Goal currency | 目标币种 | `reports:forecast.goals.goalCurrency` (WS-6 6-3). **⚠ needs owner ruling** |
| Shown in {{currency}} at today's rate ({{rate}}, {{date}}) | 按今日汇率（{{rate}}，{{date}}）以{{currency}}显示 | `forecast.goals.shownAtTodayRate`: a goal stated in the other currency (WS-6 6-3). **⚠ needs owner ruling** |
| Evaluated in {{currency}} | 按{{currency}}评估 | `forecast.goals.evaluatedIn`: Your Path when the evaluation currency differs from the view (WS-6 6-3). **⚠ needs owner ruling** |
| Enter the target amount in {{currency}} to change the goal currency. | 更改目标币种需同时填写以{{currency}}计的目标金额。 | `forecast.goals.currencyChangeNeedsAmount`: editing a goal's currency never relabels the amount (WS-6 6-3). **⚠ needs owner ruling** |

---

## System & data-model terms

These describe Huinsight's own machinery. Several are internal jargon that leaks into Operations and
audit pages; they need Chinese that is *explanatory*, because a literal rendering means nothing
to a reader who has not read the architecture docs.

| English | 简体中文 | Notes |
|---|---|---|
| Sync | 同步 | Full sync → 完整同步. Market-only → 行情同步. |
| Snapshot | 快照 | 持仓快照 where the object needs naming. |
| Snapshot date | 快照日期 | |
| Reader | 数据源 | **Owner ruling 2026-08-22** — reader and source collapse to one Chinese term, 数据源. The English inconsistency is not reproduced in Chinese. |
| Source | 数据源 | The file or feed itself (Schwab CSV, IBKR Flex, …). |
| Authority (reader-first authority model) | 权威来源 | The source of truth for a value. Co-authority (Schwab + IBKR) → 双权威来源. |
| Shadow row | 影子记录 | **Owner ruling 2026-08-22.** `is_shadow=TRUE` means **superseded** — an older snapshot kept for point-in-time history — **not invalid**. Never write Chinese around this term that implies bad or discardable data. |
| Stale | 陈旧 | A reader that has stopped reporting. |
| Integrity check | 数据完整性检查 | 20 checks; 6 are blocking. Blocking → 阻断性, advisory → 提示性. |
| Data source health | 数据源健康度 | |
| Freshness | 数据新鲜度 | |
| Reconciliation | 对账 | |
| Classification | 分类 | Taxonomy → 分类体系. |
| Taxonomy class | 资产类别 | |
| Tier | 梯队 | **Owner ruling.** Not 层级. Mirrors `asset_tiers.name`. |
| Risk Profiles | 风险偏好配置 | **Owner ruling.** |
| Income & Expense | 收支 | **Owner ruling**, overruling 月度收支. |
| Switch language / currency | 切换语言 / 切换币种 | **Owner ruling** — generic, not "switch to Chinese". |
| Refresh data | 刷新数据 | Existing copy in `Valuation.tsx`. |
| Import | 导入 | |
| Audit | 审计 | |
| Verification | 核验 | |

### ⚠ reader vs source — one open inconsistency

The English UI uses "reader" and "source" more or less interchangeably (Settings says
*sources*; the architecture says *7 readers*). English tolerates the slippage; Chinese will
expose it, because 数据读取器 and 数据源 are visibly different words. Two options for the
owner:

1. Collapse to 数据源 everywhere in the UI, and keep 读取器 for docs and logs only.
2. Keep both, and fix the English to match (rename Settings' "sources" to "readers").

Option 1 is proposed as the default: the user configures files, not components.

---

## Values that come from the database

These render from data, not from the catalog. **Display them verbatim** — do not add a
translation, and do not "improve" the spacing.

**Tiers** (`asset_tiers.name`): `第一梯队 (底仓/价值型)` · `第二梯队 (辅助/分散)` ·
`第三梯队 (交易/择时)`

**Risk profiles** (`risk_profiles.name`): `保守型` · `均衡型` · `成长型` · `进取型`

**Taxonomy classes** (`taxonomy_classes.name` → `name_cn`):

| EN | 中文 | | EN | 中文 |
|---|---|---|---|---|
| Equity | 股票 | | Gold | 黄金 |
| US Equity | 美股 | | Commodity | 商品 |
| CN Equity | A股 | | Energy | 能源 |
| HK ETF | 港股 | | Crypto | 加密货币 |
| Fixed Income | 固定收益 | | Alternative | 另类投资 |
| CN Bonds | 国债 | | Insurance | 保险 |
| US Bonds | 美债 | | Property | 住宅地产 |
| Cash | 现金 | | Real Estate | 房地产 |
| Cash Checking | 活期存款 | | SMB | 创业投资 |
| Cash Deposit | 定期存款 | | Money Market | 货币市场 |
| Bank Wealth | 银行理财 | | | |

Note the known asymmetry, recorded and deliberately not fixed here:
`taxonomy_classes.name_cn` is English-primary with a Chinese translation column, while
`asset_tiers.name_en` and `risk_profiles.name_en` are Chinese-primary with an (empty) English
column. Reconciling them is a later ADR, not part of Program BIL.

---

## Asset-type labels

From `Valuation.tsx`, already in the product:

| Code | 中文 |
|---|---|
| `US_STOCK` | 美股个股 |
| `US_INDEX` | 美股指数 ETF |
| `HK_INDEX` | 港股指数 ETF |
| `CN_INDEX` | A股宽基指数 |
| `CN_MARKET` | A股市场板块 |

---

## AI advisor

The advisor's Chinese is **already written** — `src/services/ai_advisor/prompts.py` has been in
production. Reuse its wording rather than inventing a second vocabulary for the same ideas.

Section labels are resolved from the frontend catalog against **stable ASCII IDs**, never taken
from the model's output. WS-5 owns `aiAdvisor.json`; these are the canonical display strings.

**Brief sections** — `宏观形势` · `持仓分析与风险预警` · `风险预警汇总` · `操作建议` ·
`明日关注`

**Review sections** — `交易汇总` · `建议准确性` · `组合表现` · `经验沉淀` · `准则更新建议`

**Accuracy tiers** — `high` → 高准确度 · `medium` → 中准确度 · `low` → 低准确度. These are an
enum now; the Chinese is a display label, never a matched value.

**Investment-philosophy vocabulary**, verbatim from the persona prompt: 安全边际 · 能力圈 ·
逆向思维 · 再平衡纪律 · 集中度控制 · 价值投资 · 防御缺口 · 决策质量 · 行为偏差.

---

## Adding a term

1. Grep the product first — `schema.sql`, `prompts.py`, `Valuation.tsx`, the seeds, the DB
   tables. An existing spelling beats a new one, even a worse existing spelling.
2. Add the row here, in the right table, in the same commit as the string that needs it.
3. If two English words map to one Chinese word (or the reverse), say so in Notes — that is
   exactly where drift starts. See the two `Contribution` rows.
4. Unsure? Add the row, mark it **⚠ needs owner ruling**, and use it consistently in the
   meantime. A consistent wrong term is one `sed` away from right; an inconsistent one is not.

---

## Open rulings

| # | Term | Question |
|---|---|---|
| 5 | Compass Report | **RESOLVED 2026-08-22** — English becomes "Allocation Report", Chinese 资产配置报告. |
