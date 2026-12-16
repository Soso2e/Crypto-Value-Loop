# 研究サイクル #13 検証結果: 戦略E + funding混雑ブロック（2026-12-16）

生成: 2026-12-16 13:07 UTC
仮説: Skip new E entries for a symbol while its trailing 21-settlement (7d) mean funding rate > 0.05%/8h (5x baseline, ~55%/yr paid by longs); exits/sizing (incl. live-e2 DD taper)/thresholds unchanged. One threshold, one window, one trial.
方法: daily bars, common period all 6 symbols, 50/50 chronological split, SINGLE 10,000 USDT account (live shape, cycle #5 engine), 200-day signal warmup before each segment for BOTH variants, base = live-e2 params (DD taper 5%/x0.5), gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next open, 20% catastrophe stop; funding = Binance archive monthly fundingRate (live would read OKX settled rates); unknown/stale funding never blocks; 6 sequential folds
データ: 共通期間 2318 日 (2020-08-11 .. 2026-12-15, 分割点 2023-10-14, warmup 200 日, フォールド 6 × 約353 日)
試行数: 1 hypothesis, 1 threshold/window (fixed before running); trial ledger 16 -> 17; folds are a robustness criterion, not a variant

## 結果（単一口座10,000 USDT、base=live-e2）

| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 最大DD | Sharpe(年率) | Calmar | 最終残高 | ブロック回数 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E_base_train | 2021-02-27..2023-10-13 | 18067.87 | 137 | 33.6% | 131.88 | 598.75 | 20.7% | 1.6738 | 8.7411 | 28067.87 | 0 |
| E_funding_block_train | 2021-02-27..2023-10-13 | 16358.07 | 131 | 34.4% | 124.87 | 548.12 | 20.2% | 1.6637 | 8.09 | 26358.07 | 52 |
| E_base_test | 2023-10-14..2026-12-15 | 16425.23 | 190 | 33.2% | 86.45 | 751.91 | 16.6% | 1.5987 | 9.8709 | 26425.23 | 0 |
| E_funding_block_test | 2023-10-14..2026-12-15 | 16425.23 | 190 | 33.2% | 86.45 | 751.91 | 16.6% | 1.5987 | 9.8709 | 26425.23 | 0 |

### E_base_train 銘柄別 / 年別エクイティ変化

BTCUSDT 1073.79 (23戦), ETHUSDT 1520.49 (23戦), SOLUSDT 8258.09 (24戦), BNBUSDT 1413.3 (25戦), XRPUSDT 2612.87 (18戦), DOGEUSDT 3189.33 (24戦)
2021: +17027.28, 2022: -1959.72, 2023: +3000.32
シグナル 174 / ゲート除外 37 / fundingブロック 0 / 逓減 121 / 保有中央値 9 日 / 最大同時建玉 6

### E_funding_block_train 銘柄別 / 年別エクイティ変化

BTCUSDT 881.3 (23戦), ETHUSDT 2029.62 (23戦), SOLUSDT 9311.13 (23戦), BNBUSDT 1626.36 (25戦), XRPUSDT 3108.69 (17戦), DOGEUSDT -599.03 (20戦)
2021: +15380.87, 2022: -1840.35, 2023: +2817.54
シグナル 214 / ゲート除外 31 / fundingブロック 52 / 逓減 115 / 保有中央値 9 日 / 最大同時建玉 6

### E_base_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1747.43 (31戦), ETHUSDT 2016.62 (32戦), SOLUSDT 5174.47 (31戦), BNBUSDT 1520.01 (35戦), XRPUSDT 2548.44 (34戦), DOGEUSDT 3418.25 (27戦)
2023: +7079.13, 2024: +10076.42, 2025: -11.68, 2026: -718.65
シグナル 201 / ゲート除外 11 / fundingブロック 0 / 逓減 163 / 保有中央値 10.5 日 / 最大同時建玉 6

### E_funding_block_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1747.43 (31戦), ETHUSDT 2016.62 (32戦), SOLUSDT 5174.47 (31戦), BNBUSDT 1520.01 (35戦), XRPUSDT 2548.44 (34戦), DOGEUSDT 3418.25 (27戦)
2023: +7079.13, 2024: +10076.42, 2025: -11.68, 2026: -718.65
シグナル 201 / ゲート除外 11 / fundingブロック 0 / 逓減 163 / 保有中央値 10.5 日 / 最大同時建玉 6

## 6分割フォールド（各cold 10,000、warmup 200日）

| フォールド | 期間 | base純利益 | base最大DD | ブロック純利益 | ブロック最大DD | base取引 | ブロック取引 | ブロック回数 |
|---|---|---|---|---|---|---|---|---|
| 1 | 2021-02-27..2022-02-14 | 16291.15 | 15.8% | 14689.59 | 15.3% | 44 | 38 | 52 |
| 2 | 2022-02-15..2023-02-02 | 344.66 | 13.6% | 344.66 | 13.6% | 54 | 54 | 0 |
| 3 | 2023-02-03..2024-01-21 | 3298.66 | 10.3% | 3298.66 | 10.3% | 65 | 65 | 0 |
| 4 | 2024-01-22..2025-01-08 | 7588.69 | 14.5% | 7588.69 | 14.5% | 62 | 62 | 0 |
| 5 | 2025-01-09..2025-12-27 | 769.24 | 11.2% | 769.24 | 11.2% | 55 | 55 | 0 |
| 6 | 2025-12-28..2026-12-15 | -430.55 | 12.4% | -430.55 | 12.4% | 54 | 54 | 0 |

DDが悪化しなかったフォールド: 6/6、純利益が悪化しなかったフォールド: 5/6（記述）

## 事前登録基準の判定

- ✅ test net PnL > 0 after costs
- ❌ test max DD >= 2pp below base test max DD
- ✅ test net PnL >= 70% of base (or >= base if base <= 0)
- ✅ test trades >= 30 and >= 50% of base test trades
- ✅ train net PnL > 0 and train max DD not worse than base by > 1pp
- ✅ variant max DD <= base max DD in at least 4 of 6 sequential folds

**判定: 基準未達 → ブロック採用しない (live-e2不変)**

採否の最終記録は docs/research_cycle.md のサイクル #13。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
