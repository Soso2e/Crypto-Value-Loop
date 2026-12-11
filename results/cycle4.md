# 研究サイクル #4 検証結果: 戦略D 日次トレンド（2026-12-11）

生成: 2026-12-11 13:12 UTC
方法: daily bars; per-symbol 50/50 chronological split; each symbol own 10,000 USDT; signal at close fills next open; fee 0.1%/side; slippage proxy floor 5bp; gate v2; max hold 365d; 20% catastrophe stop
パラメータ（文献由来・固定）: {"lookback_days": 28, "entry_threshold": 0.01, "exit_threshold": -0.01, "vol_window": 20, "target_ann_vol": 0.4, "max_fraction": 0.25}
試行数: 1 primary configuration (lookback 28) + 3 descriptive companions (fee2x, lookback 14, lookback 56); descriptive variants are not selection candidates

## データ（日次足・確定足のみ）

- BTCUSDT: 3403 本 (2017-08-17 .. 2026-12-10)
- ETHUSDT: 3403 本 (2017-08-17 .. 2026-12-10)
- SOLUSDT: 2313 本 (2020-08-11 .. 2026-12-10)
- BNBUSDT: 3322 本 (2017-11-06 .. 2026-12-10)
- XRPUSDT: 3143 本 (2018-05-04 .. 2026-12-10)
- DOGEUSDT: 2716 本 (2019-07-05 .. 2026-12-10)

## 結果（6銘柄合算、各銘柄独立10,000 USDT）

| 変種 | 純利益 | 取引 | 勝率 | 1取引あたり | 手数料 | 保有中央値(日) | 平均想定元本 | 最悪銘柄DD | 非負銘柄 |
|---|---|---|---|---|---|---|---|---|---|
| D_daily28_test | 21344.72 | 293 | 36.2% | 72.85 | 1803.57 | 6 | 3038.27 | 28.2% | 6/6 |
| D_daily28_train | 53571.29 | 241 | 33.2% | 222.29 | 1700.61 | 6 | 3413.56 | 31.5% | 6/6 |
| D_daily28_test_fee2x | 19393.89 | 293 | 35.8% | 66.19 | 3561.15 | 6 | 2999.36 | 29.1% | 6/6 |
| D_daily14_test_descriptive | 22975.02 | 402 | 35.8% | 57.15 | 2547.56 | 6.0 | 3136.86 | 25.7% | 6/6 |
| D_daily56_test_descriptive | 20043.13 | 205 | 35.1% | 97.77 | 1215.3 | 7 | 2912.27 | 28.9% | 6/6 |

## 銘柄別（主構成 test）

| 銘柄 | test期間 | 純利益 | 取引 | 勝率 | 最大DD | 最終残高 |
|---|---|---|---|---|---|---|
| BNBUSDT | 2022-05-25..2026-12-10 | 3334.31 | 59 | 37.3% | 16.2% | 13334.31 |
| BTCUSDT | 2022-04-14..2026-12-10 | 3387.69 | 51 | 39.2% | 10.8% | 13387.69 |
| DOGEUSDT | 2023-03-24..2026-12-10 | 4745.72 | 41 | 41.5% | 21.4% | 14745.72 |
| ETHUSDT | 2022-04-14..2026-12-10 | 4067.38 | 54 | 37.0% | 14.9% | 14067.38 |
| SOLUSDT | 2023-10-11..2026-12-10 | 4553.38 | 32 | 34.4% | 16.2% | 14553.38 |
| XRPUSDT | 2022-08-22..2026-12-10 | 1256.24 | 56 | 28.6% | 28.2% | 11256.24 |

## 参考: test期間バイ・アンド・ホールド騰落率

BNBUSDT +35.3%, BTCUSDT +17.5%, DOGEUSDT -37.0%, ETHUSDT -52.0%, SOLUSDT +163.5%, XRPUSDT +127.0%

## 事前登録基準の判定

- ✅ test pooled net PnL > 0 after costs
- ✅ test trades >= 30
- ✅ train pooled net PnL > 0
- ✅ worst per-symbol test max DD <= 30%
- ✅ >= 4 of 6 symbols test net PnL >= 0

**判定: 全基準通過 → ライブ採用可**

採否の最終記録は docs/research_cycle.md のサイクル #4。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
