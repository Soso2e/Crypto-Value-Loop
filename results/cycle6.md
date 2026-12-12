# 研究サイクル #6 検証結果: 戦略E 複数ホライズン日次トレンド（2026-12-13）

生成: 2026-12-12 15:21 UTC
方法: daily bars, common period all 6 symbols, 50/50 chronological split, SINGLE 10,000 USDT account (live shape, cycle #5 engine), sequential symbol order, sizing fraction of remaining cash, gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next open, 20% catastrophe stop
データ: 共通期間 2314 日 (2020-08-11 .. 2026-12-11, 分割点 2023-10-12)
定式化: {'horizons_days': [7, 14, 28], 'vote_threshold': 0.01, 'entry_score': 2, 'exit_score': -1, 'target_ann_vol': 0.3, 'max_fraction': 0.2, 'vol_window': 20, 'stop_loss_pct': 0.2}
候補選定: Funding carry rejected on measured feasibility (fapi geo-blocked from this VM; archive monthly/lagged; runner ledger is single-leg). ML meta-labelling needs evaluation infra that does not exist yet. Volume-shock reversal already rejected cycle #3. Chosen: multi-horizon daily trend (prior-research #1) + cycle #5 sizing fix.
試行数: 1 E formulation (literature-fixed horizons/thresholds, sizing from portfolio-vol argument); D base re-run as comparator; fee-x2 robustness only. No variants tried for selection.

## 結果（単一口座10,000 USDT）

| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 最大DD | Sharpe(年率) | Calmar | 最終残高 | 最大グロス | 平均グロス |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D_base_train | 2020-08-11..2023-10-11 | 69986.06 | 196 | 33.7% | 357.07 | 4118.02 | 41.9% | 1.5713 | 16.7031 | 79986.06 | 89.3% | 42.0% |
| E_multi_train | 2020-08-11..2023-10-11 | 98956.48 | 155 | 34.8% | 638.43 | 3614.17 | 28.4% | 1.9511 | 34.8684 | 108956.48 | 85.1% | 30.4% |
| D_base_test | 2023-10-12..2026-12-11 | 10793.61 | 214 | 36.4% | 50.44 | 1184.64 | 39.1% | 0.8776 | 2.7612 | 20793.61 | 88.8% | 43.5% |
| E_multi_test | 2023-10-12..2026-12-11 | 11367.01 | 190 | 31.6% | 59.83 | 886.15 | 20.9% | 1.1177 | 5.4284 | 21367.01 | 82.9% | 32.5% |
| E_multi_test_fee_x2 | 2023-10-12..2026-12-11 | 10368.04 | 190 | 30.5% | 54.57 | 1726.56 | 22.3% | 1.0542 | 4.6473 | 20368.04 | 83.0% | 32.5% |

### D_base_train 銘柄別 / 年別エクイティ変化

BTCUSDT 7206.2 (30戦), ETHUSDT 7925.09 (38戦), SOLUSDT 32668.11 (23戦), BNBUSDT 16454.3 (41戦), XRPUSDT 1557.43 (32戦), DOGEUSDT 4174.93 (32戦)
2020: +6955.85, 2021: +78568.46, 2022: -24592.50, 2023: +9054.25
シグナル 468 / ゲート除外 272 / 保有中央値 5.0 日 / 最大同時建玉 6

### E_multi_train 銘柄別 / 年別エクイティ変化

BTCUSDT 12238.49 (26戦), ETHUSDT 10466.95 (26戦), SOLUSDT 35163.72 (24戦), BNBUSDT 18734.03 (33戦), XRPUSDT 14831.46 (22戦), DOGEUSDT 7521.83 (24戦)
2020: +5313.52, 2021: +87261.04, 2022: -11643.60, 2023: +18025.52
シグナル 350 / ゲート除外 195 / 保有中央値 10 日 / 最大同時建玉 6

### D_base_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1009.63 (38戦), ETHUSDT 2179.87 (35戦), SOLUSDT 2365.06 (30戦), BNBUSDT 1731.16 (36戦), XRPUSDT -924.37 (42戦), DOGEUSDT 4432.25 (33戦)
2023: +2318.56, 2024: +13248.67, 2025: -2908.60, 2026: -1865.03
シグナル 215 / ゲート除外 1 / 保有中央値 6.0 日 / 最大同時建玉 6

### E_multi_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1384.96 (31戦), ETHUSDT 2334.72 (32戦), SOLUSDT 1542.48 (31戦), BNBUSDT 1462.36 (35戦), XRPUSDT 1551.65 (34戦), DOGEUSDT 3090.83 (27戦)
2023: +1949.42, 2024: +9580.30, 2025: +720.34, 2026: -883.04
シグナル 200 / ゲート除外 10 / 保有中央値 10.0 日 / 最大同時建玉 6

### E_multi_test_fee_x2 銘柄別 / 年別エクイティ変化

BTCUSDT 1197.41 (31戦), ETHUSDT 2119.74 (32戦), SOLUSDT 1404.41 (31戦), BNBUSDT 1285.07 (35戦), XRPUSDT 1398.49 (34戦), DOGEUSDT 2962.92 (27戦)
2023: +1924.54, 2024: +9210.81, 2025: +364.96, 2026: -1132.27
シグナル 200 / ゲート除外 10 / 保有中央値 10.0 日 / 最大同時建玉 6

## 事前登録基準の判定

- ✅ test net PnL > 0 after costs (single 10,000 account)
- ✅ train net PnL > 0
- ✅ test max DD <= 30% and >= 5pp below D base test max DD
- ✅ test trades >= 30
- ✅ test net PnL > 0 with fees doubled
- ✅ test Calmar (net PnL % / max DD) >= D base test Calmar

**判定: 全基準通過 → E採用可 (live-e1)**

採否の最終記録は docs/research_cycle.md のサイクル #6。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
