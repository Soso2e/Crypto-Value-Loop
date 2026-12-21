# 研究サイクル #19 検証結果（2026-12-21）: D/Eライブ取引ゼロは通常か（コールドスタート待ち時間）

生成: 2026-12-21 13:06 UTC
仮説: D (10d live) / E (9d live) zero trades are historically ordinary: live waits within test p90 cold-start wait and signal-day frequency not collapsed vs train.
方法: any-symbol entry-signal OR series on common closed daily bars (200d warmup); cold-start wait = days from start to first signal day; starts need >=180d remaining data, split 50/50 by time; overlapping starts are correlated

| 戦略 | 半分 | 開始日数 | 待ち中央値 | 平均 | p75 | p90 | p95 | 最大 | ライブ待ち超の割合 | シグナル日頻度 |
|---|---|---|---|---|---|---|---|---|---|---|
| D_daily_trend | train | 971 | 0日 | 3.12日 | 2日 | 12日 | 19日 | 41日 | 11.3% | 69.4% |
| D_daily_trend | test | 972 | 0.0日 | 3.32日 | 1日 | 13日 | 23日 | 50日 | 11.6% | 72.7% |
| E_multi_horizon_trend | train | 971 | 0日 | 4.91日 | 7日 | 16日 | 24日 | 43日 | 19.8% | 52.1% |
| E_multi_horizon_trend | test | 972 | 0.0日 | 4.9日 | 6日 | 18日 | 26日 | 45日 | 18.5% | 56.7% |

## 現在のシグナル空白期間（記述統計、事前登録基準外）

- D_daily_trend: 最終シグナル日 2026-10-18、現在の空白 63日（継続中）／完了済み空白 77件、最長 50日、p95 30日
- E_multi_horizon_trend: 最終シグナル日 2026-10-06、現在の空白 75日（継続中）／完了済み空白 115件、最長 45日、p95 32日

## 現在のシグナルスナップショット（直近確定日足）

| 銘柄 | 終値 | D 28日リターン（建玉>+1%） | E 7/14/28日 | Eスコア（建玉>=+2） |
|---|---|---|---|---|
| BTCUSDT | 46905.78 | -23.45% | -1.75% / 1.03% / -23.45% | -1 |
| ETHUSDT | 1558.99 | -9.59% | 6.53% / 8.87% / -9.59% | 1 |
| SOLUSDT | 60.09 | -15.04% | 4.60% / -1.81% / -15.04% | -1 |
| BNBUSDT | 453.1 | -19.03% | 0.42% / -1.19% / -19.03% | -2 |
| XRPUSDT | 0.7913 | -14.82% | 1.15% / 2.79% / -14.82% | 1 |
| DOGEUSDT | 0.05003 | -9.64% | 4.58% / 2.00% / -9.64% | 1 |

## 事前登録基準の判定

- ✅ D live wait 10d <= test p90 cold-start wait
- ✅ E live wait 9d <= test p90 cold-start wait
- ✅ test signal-day frequency >= 0.5x train, both D and E

**判定: D/Eの取引ゼロは歴史的に通常の範囲（ライブ不変）**

留保: signal presence is necessary, not sufficient, for a live entry (risk gate/sizing could still block; audit shows D/E never reached the gate). Waiting-time shares are overlapping-start shares, not independent probabilities. History includes the live period itself.
採否の最終記録は docs/research_cycle.md のサイクル #19。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
