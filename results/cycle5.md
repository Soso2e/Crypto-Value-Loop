# 研究サイクル #5 検証結果: 戦略D 合算エクスポージャ上限60%（2026-12-12）

生成: 2026-12-12 13:03 UTC
方法: daily bars, common period all 6 symbols, 50/50 chronological split, SINGLE 10,000 USDT account (live shape, not cycle #4 pooled), sequential symbol order, sizing fraction of remaining cash, gate v2, fee 0.1%/side, slippage proxy floor 5bp, signal at close fills next open, 20% catastrophe stop
データ: 共通期間 2314 日 (2020-08-11 .. 2026-12-11, 分割点 2023-10-12)
試行数: 1 hypothesis, 1 cap value (60%, derived from 40% vol target / ~70% asset vol, fixed before running)

## 結果（単一口座10,000 USDT）

| 変種 | 期間 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 最大DD | 最終残高 | 最大グロス | 平均グロス | 最大同時建玉 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| base_no_cap_train | 2020-08-11..2023-10-11 | 69986.06 | 196 | 33.7% | 357.07 | 4118.02 | 41.9% | 79986.06 | 89.3% | 42.0% | 6 |
| cap60_train | 2020-08-11..2023-10-11 | 37160.98 | 163 | 34.4% | 227.98 | 2238.36 | 38.9% | 47160.98 | 77.5% | 36.4% | 5 |
| base_no_cap_test | 2023-10-12..2026-12-11 | 10793.61 | 214 | 36.4% | 50.44 | 1184.64 | 39.1% | 20793.61 | 88.8% | 43.5% | 6 |
| cap60_test | 2023-10-12..2026-12-11 | 7916.32 | 174 | 35.6% | 45.5 | 883.81 | 37.6% | 17916.32 | 73.7% | 37.0% | 6 |

### base_no_cap_train 銘柄別 / 年別エクイティ変化

BTCUSDT 7206.2 (30戦), ETHUSDT 7925.09 (38戦), SOLUSDT 32668.11 (23戦), BNBUSDT 16454.3 (41戦), XRPUSDT 1557.43 (32戦), DOGEUSDT 4174.93 (32戦)
2020: +6955.85, 2021: +78568.46, 2022: -24592.50, 2023: +9054.25
シグナル 468 / ゲート除外 272 / cap見送り 0 / cap縮小 0 / 保有中央値 5.0 日

### cap60_train 銘柄別 / 年別エクイティ変化

BTCUSDT 7035.13 (25戦), ETHUSDT 8578.81 (37戦), SOLUSDT 5006.01 (17戦), BNBUSDT 15648.63 (35戦), XRPUSDT 8208.09 (27戦), DOGEUSDT -7315.68 (22戦)
2020: +7155.27, 2021: +41190.11, 2022: -16650.97, 2023: +5466.56
シグナル 1011 / ゲート除外 388 / cap見送り 460 / cap縮小 49 / 保有中央値 5 日

### base_no_cap_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1009.63 (38戦), ETHUSDT 2179.87 (35戦), SOLUSDT 2365.06 (30戦), BNBUSDT 1731.16 (36戦), XRPUSDT -924.37 (42戦), DOGEUSDT 4432.25 (33戦)
2023: +2318.56, 2024: +13248.67, 2025: -2908.60, 2026: -1865.03
シグナル 215 / ゲート除外 1 / cap見送り 0 / cap縮小 0 / 保有中央値 6.0 日

### cap60_test 銘柄別 / 年別エクイティ変化

BTCUSDT 1243.27 (38戦), ETHUSDT 1704.05 (28戦), SOLUSDT 1759.46 (27戦), BNBUSDT 2016.77 (33戦), XRPUSDT -3332.58 (26戦), DOGEUSDT 4525.36 (22戦)
2023: +2240.88, 2024: +9608.25, 2025: -3239.18, 2026: -693.63
シグナル 856 / ゲート除外 65 / cap見送り 617 / cap縮小 45 / 保有中央値 5.0 日

## 事前登録基準の判定

- ❌ test max DD >= 3pp lower than no-cap base
- ✅ test net PnL >= 70% of base (or >= base if base <= 0)
- ✅ train max DD not worse than base by > 1pp
- ✅ test trades >= 30 and >= 80% of base test trades

**判定: 基準未達 → cap採用しない (live-d1不変)**

採否の最終記録は docs/research_cycle.md のサイクル #5。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
