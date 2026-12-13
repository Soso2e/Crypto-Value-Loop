# 研究サイクル #8 検証結果: 戦略E + 200日SMA長期レジームフィルター（2026-12-13）

生成: 2026-12-13 13:06 UTC
仮説: E entries additionally require daily close > SMA(200d); exits/sizing/thresholds unchanged. One window (200d, conventional long-term trend), one trial.
方法: daily bars, common period all 6 symbols, 50/50 chronological split, SINGLE 10,000 USDT account (live shape, cycle #5 engine), 200-day signal warmup before each segment for BOTH variants (live has full history; base therefore differs from cycle #6), gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next open, 20% catastrophe stop; 6 sequential equal folds after the initial warmup, each cold 10,000 with preceding 200-day warmup
データ: 共通期間 2315 日 (2020-08-11 .. 2026-12-12, 分割点 2023-10-12, warmup 200 日, フォールド 6 × 約352 日)
試行数: 1 hypothesis, 1 window (200d fixed before running); folds are a robustness criterion, not a variant

## 結果（単一口座10,000 USDT）

| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 最大DD | Sharpe(年率) | Calmar | 最終残高 | 最大グロス | 平均グロス |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E_base_train | 2021-02-27..2023-10-11 | 21936.21 | 137 | 33.6% | 160.12 | 1035.11 | 28.4% | 1.5628 | 7.7295 | 31936.21 | 85.3% | 28.8% |
| E_sma200_train | 2021-02-27..2023-10-11 | 19719.6 | 75 | 41.3% | 262.93 | 591.8 | 21.2% | 1.6561 | 9.3105 | 29719.6 | 85.3% | 20.5% |
| E_base_test | 2023-10-12..2026-12-12 | 20251.19 | 190 | 33.2% | 106.59 | 1246.85 | 20.9% | 1.4829 | 9.6711 | 30251.19 | 82.9% | 34.3% |
| E_sma200_test | 2023-10-12..2026-12-12 | 17870.45 | 133 | 33.1% | 134.36 | 797.19 | 22.3% | 1.4791 | 7.9993 | 27870.45 | 83.4% | 26.5% |

### E_base_train 銘柄別 / 年別エクイティ変化

BTCUSDT 2492.06 (23戦), ETHUSDT 2319.08 (23戦), SOLUSDT 10277.66 (24戦), BNBUSDT 797.04 (25戦), XRPUSDT 3871.96 (18戦), DOGEUSDT 2178.41 (24戦)
2021: +20065.61, 2022: -3412.85, 2023: +5283.45
シグナル 174 / ゲート除外 37 / 保有中央値 9 日 / 最大同時建玉 6

### E_sma200_train 銘柄別 / 年別エクイティ変化

BTCUSDT 2305.64 (11戦), ETHUSDT 1342.36 (16戦), SOLUSDT 10350.95 (12戦), BNBUSDT 895.0 (14戦), XRPUSDT 1089.27 (13戦), DOGEUSDT 3736.39 (9戦)
2021: +21292.79, 2022: -1257.92, 2023: -315.27
シグナル 110 / ゲート除外 35 / 保有中央値 14 日 / 最大同時建玉 6

### E_base_test 銘柄別 / 年別エクイティ変化

BTCUSDT 2533.6 (31戦), ETHUSDT 3640.73 (32戦), SOLUSDT 4906.12 (31戦), BNBUSDT 2209.84 (35戦), XRPUSDT 2565.03 (34戦), DOGEUSDT 4395.86 (27戦)
2023: +7079.13, 2024: +13402.41, 2025: +1019.86, 2026: -1250.21
シグナル 201 / ゲート除外 11 / 保有中央値 10.5 日 / 最大同時建玉 6

### E_sma200_test 銘柄別 / 年別エクイティ変化

BTCUSDT 2819.69 (22戦), ETHUSDT 2725.83 (19戦), SOLUSDT 4943.36 (21戦), BNBUSDT 2191.86 (28戦), XRPUSDT 2634.5 (25戦), DOGEUSDT 2555.21 (18戦)
2023: +6745.64, 2024: +11821.15, 2025: -1341.73, 2026: +645.40
シグナル 142 / ゲート除外 9 / 保有中央値 11 日 / 最大同時建玉 6

## 6分割フォールド（各cold 10,000、warmup 200日）

| フォールド | 期間 | base純利益 | base最大DD | フィルター純利益 | フィルター最大DD | base取引 | フィルター取引 |
|---|---|---|---|---|---|---|---|
| 1 | 2021-02-27..2022-02-13 | 18640.43 | 19.1% | 21292.79 | 16.1% | 44 | 35 |
| 2 | 2022-02-14..2023-01-31 | 1385.54 | 18.7% | 354.52 | 14.8% | 54 | 10 |
| 3 | 2023-02-01..2024-01-18 | 5254.53 | 13.8% | 4380.3 | 14.1% | 65 | 53 |
| 4 | 2024-01-19..2025-01-04 | 8740.03 | 18.6% | 7921.02 | 22.3% | 60 | 53 |
| 5 | 2025-01-05..2025-12-22 | 297.34 | 15.0% | -504.02 | 15.2% | 61 | 52 |
| 6 | 2025-12-23..2026-12-12 | -396.87 | 16.1% | 237.06 | 6.6% | 54 | 13 |

DDが悪化しなかったフォールド: 3/6、純利益が悪化しなかったフォールド: 2/6（記述）

## 事前登録基準の判定

- ✅ test net PnL > 0 after costs
- ❌ test max DD >= 2pp below E base test max DD
- ✅ test net PnL >= 70% of base (or >= base if base <= 0)
- ✅ test trades >= 30 and >= 50% of base test trades
- ✅ train net PnL > 0 and train max DD not worse than base by > 1pp
- ❌ filtered max DD <= base max DD in at least 4 of 6 sequential folds

**判定: 基準未達 → フィルター採用しない (live-e1不変)**

採否の最終記録は docs/research_cycle.md のサイクル #8。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
