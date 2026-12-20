# 研究サイクル #17 検証結果（2026-12-20）: F証拠金管理シミュレーション

生成: 2026-12-20 13:06 UTC
仮説: Once-daily action at the warning margin ratio (7.14%) -- top-up or proportional trim -- brings the 90-day liquidation cohort share to <=5%; trimming earlier (25% ratio) does so while retaining >=50% mean carry.
方法: Entry cohorts as cycle #16 (full 90d forward window; 50/50 split on entry date 2023-05-15); liquidation checked on daily high before the close action; funding/basis ignored. Overlapping cohorts correlated.
エントリー期間: 2020-01-01..2026-09-21

## train（6847コホート）

| 政策 | 清算到達率 | 発動コホート | 平均発動回数 | 残存qty平均 | 残存qty中央値 | 追加資金p95(配分比) |
|---|---|---|---|---|---|---|
| baseline | 38.849% | 0.0% | 0 | 61.15% | 100.0% | - |
| topup_warn | 24.186% | 23.97% | 0.286 | 75.81% | 100.0% | 46.99% |
| rebalance_warn | 24.186% | 23.97% | 0.286 | 58.69% | 100.0% | - |
| rebalance_early | 12.341% | 60.01% | 1.109 | 51.06% | 44.75% | - |

## test（7350コホート）

| 政策 | 清算到達率 | 発動コホート | 平均発動回数 | 残存qty平均 | 残存qty中央値 | 追加資金p95(配分比) |
|---|---|---|---|---|---|---|
| baseline | 27.17% | 0.0% | 0 | 72.83% | 100.0% | - |
| topup_warn | 12.422% | 20.64% | 0.219 | 87.58% | 100.0% | 44.64% |
| rebalance_warn | 12.422% | 20.64% | 0.219 | 70.36% | 100.0% | - |
| rebalance_early | 2.027% | 51.48% | 0.905 | 62.34% | 49.22% | - |

銘柄別 清算到達率（test、baseline → rebalance_early）: BTCUSDT 17.143% → 0.0%, ETHUSDT 27.347% → 0.0%, SOLUSDT 41.633% → 0.0%, BNBUSDT 18.612% → 0.0%, XRPUSDT 27.673% → 7.592%, DOGEUSDT 30.612% → 4.571%

## 事前登録基準の判定

- ❌ test: rebalance-at-warning liquidation share <=5%
- ❌ test: top-up-at-warning liquidation share <=5%
- ✅ test: rebalance-early liquidation share <=5% and mean remaining qty >=50%
- ❌ train: rebalance-early liquidation share <=5%
- ✅ test: top-up-at-warning p95 cumulative external cash <=50% of allocated capital

**判定: 政策の採否はそその承認事項（ライブFは今日不変、数値を添えて提案する）**

採否の最終記録は docs/research_cycle.md のサイクル #17。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
