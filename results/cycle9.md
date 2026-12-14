# 研究サイクル #9 検証結果: 戦略E DD逓減サイジング＋試行台帳/DSR（2026-12-14）

生成: 2026-12-14 13:04 UTC
仮説: E new-entry notional halved while equity >= 5% below its running peak; signals/exits/sizing otherwise unchanged. Rule verbatim from prior_research #8 (2026-12-11), one threshold/factor, one trial.
方法: daily bars, common period all 6 symbols, 50/50 chronological split, SINGLE 10,000 USDT account, 200-day signal warmup before each segment for BOTH variants (cycle #8 setup), gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next open, 20% catastrophe stop; peak equity = running daily mark-to-market peak starting at 10,000 (mirrors live peak_balance); 6 sequential equal folds after the initial warmup, each cold 10,000 with preceding 200-day warmup
データ: 共通期間 2316 日 (2020-08-11 .. 2026-12-13, 分割点 2023-10-13, warmup 200 日, フォールド 6 × 約352 日)
試行数: 1 hypothesis, 1 threshold/factor pair (5% / x0.5, fixed before running); folds are a robustness criterion, not a variant; DSR is measurement, not a selection variant

## 結果（単一口座10,000 USDT）

| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 最大DD | Sharpe(年率) | Calmar | 最終残高 | 逓減回数 | 平均グロス |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E_base_train | 2021-02-27..2023-10-12 | 21760.04 | 137 | 33.6% | 158.83 | 1034.94 | 28.4% | 1.5551 | 7.6674 | 31760.05 | 0 | 28.8% |
| E_taper_train | 2021-02-27..2023-10-12 | 18004.23 | 137 | 33.6% | 131.42 | 598.68 | 20.7% | 1.6713 | 8.7103 | 28004.23 | 121 | 20.0% |
| E_base_test | 2023-10-13..2026-12-13 | 20251.19 | 190 | 33.2% | 106.59 | 1246.85 | 20.9% | 1.4829 | 9.6711 | 30251.19 | 0 | 34.3% |
| E_taper_test | 2023-10-13..2026-12-13 | 16425.23 | 190 | 33.2% | 86.45 | 751.91 | 16.6% | 1.5994 | 9.8709 | 26425.23 | 163 | 24.1% |

### E_base_train 銘柄別 / 年別エクイティ変化

BTCUSDT 2464.76 (23戦), ETHUSDT 2319.08 (23戦), SOLUSDT 10128.8 (24戦), BNBUSDT 797.04 (25戦), XRPUSDT 3871.96 (18戦), DOGEUSDT 2178.41 (24戦)
2021: +20065.61, 2022: -3412.85, 2023: +5107.29
シグナル 174 / ゲート除外 37 / 逓減 0回 / 保有中央値 9 日 / 最大同時建玉 6

### E_taper_train 銘柄別 / 年別エクイティ変化

BTCUSDT 1073.79 (23戦), ETHUSDT 1520.49 (23戦), SOLUSDT 8194.45 (24戦), BNBUSDT 1413.3 (25戦), XRPUSDT 2612.87 (18戦), DOGEUSDT 3189.33 (24戦)
2021: +17027.28, 2022: -1959.72, 2023: +2936.67
シグナル 174 / ゲート除外 37 / 逓減 121回 / 保有中央値 9 日 / 最大同時建玉 6

### E_base_test 銘柄別 / 年別エクイティ変化

BTCUSDT 2533.6 (31戦), ETHUSDT 3640.73 (32戦), SOLUSDT 4906.12 (31戦), BNBUSDT 2209.84 (35戦), XRPUSDT 2565.03 (34戦), DOGEUSDT 4395.86 (27戦)
2023: +7079.13, 2024: +13402.41, 2025: +1019.86, 2026: -1250.21
シグナル 201 / ゲート除外 11 / 逓減 0回 / 保有中央値 10.5 日 / 最大同時建玉 6

### E_taper_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1747.43 (31戦), ETHUSDT 2016.62 (32戦), SOLUSDT 5174.47 (31戦), BNBUSDT 1520.01 (35戦), XRPUSDT 2548.44 (34戦), DOGEUSDT 3418.25 (27戦)
2023: +7079.13, 2024: +10076.42, 2025: -11.68, 2026: -718.65
シグナル 201 / ゲート除外 11 / 逓減 163回 / 保有中央値 10.5 日 / 最大同時建玉 6

## フォールド別（各 cold 10,000 + warmup 200日）

| fold | base 純利益 | taper 純利益 | base 最大DD | taper 最大DD | base 取引 | taper 取引 |
|---|---|---|---|---|---|---|
| 1 | 18640.43 | 16269.66 | 19.1% | 15.8% | 44 | 44 |
| 2 | 1385.54 | 262.81 | 18.7% | 13.6% | 54 | 54 |
| 3 | 5254.53 | 3339.36 | 13.8% | 10.3% | 65 | 65 |
| 4 | 8740.03 | 7677.93 | 18.6% | 14.5% | 60 | 60 |
| 5 | 297.34 | -90.54 | 15.0% | 11.3% | 61 | 61 |
| 6 | -396.87 | -430.55 | 16.1% | 12.4% | 54 | 54 |

## 試行台帳とDeflated Sharpe（E base test半分・日次）

対象: E base, test half, daily equity returns (flat days = 0)
台帳試行数（下限）: 13
注意: ledger counts one trial per pre-registered hypothesis and is a lower bound (STEP 2 grids searched many combos; the test half itself has been reused by cycles #4-#9), so the N=50/100 sensitivities are the honest range to read

- 台帳N (N=13): Sharpe年率 1.4829 / 観測 1157日 / 歪度 0.6296 / 尖度 9.4193 / 帰無の期待最大Sharpe年率 0.9567 / PSR(>0) 0.9964 / DSR 0.8299
- N=50 (N=50): Sharpe年率 1.4829 / 観測 1157日 / 歪度 0.6296 / 尖度 9.4193 / 帰無の期待最大Sharpe年率 1.2785 / PSR(>0) 0.9964 / DSR 0.6445
- N=100 (N=100): Sharpe年率 1.4829 / 観測 1157日 / 歪度 0.6296 / 尖度 9.4193 / 帰無の期待最大Sharpe年率 1.4214 / PSR(>0) 0.9964 / DSR 0.5444

### 試行台帳

- #1: A volume-drop exit ablation (keep/drop) — kept
- #1: risk gate v2 liquidity normalisation — adopted as measurement fix
- #2: A volume-persistence entry filter — adopted live-v3
- #2: C SMA100 trend filter — rejected (trade-count criterion)
- #2: B parameter sensitivity neighbourhood — no change
- #3: B volume-shock conditioning — rejected
- #3: slow trend prototype (1h SMA168) — rejected, formulation retired
- #4: D daily 28d trend, vol-targeted — adopted live-d1
- #5: D gross-exposure cap 60% — rejected
- #6: E multi-horizon 7/14/28d vote trend — adopted live-e1
- #7: B regime decomposition (conditional filter) — no concentration, no filter
- #8: E + SMA200 long-term regime filter — rejected
- #9: E drawdown taper (DD>=5% -> size x0.5) — this cycle

## 事前登録基準の判定

- PASS test_pnl_positive: test net PnL > 0 after costs
- PASS test_dd_improves_2pp: test max DD >= 2pp below E base test max DD
- PASS test_pnl_retained_70pct: test net PnL >= 70% of base (or >= base if base <= 0)
- PASS test_trades_kept: test trades >= 30 and >= 50% of base test trades
- PASS train_consistent: train net PnL > 0 and train max DD not worse than base by > 1pp
- PASS folds_dd_not_worse_4_of_6: tapered max DD <= base max DD in at least 4 of 6 sequential folds

フォールドDD非悪化: 6/6、純利益非悪化: 0/6
**採用判定: 採用 (live-e2)**
