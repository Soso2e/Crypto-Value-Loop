# 研究サイクル #16 検証結果（2026-12-19）: F清算警告の妥当性

生成: 2026-12-19 13:05 UTC
仮説: Spot-only +40% warning precedes the +50% liquidation level by >=1 day in >=90% of cases; basis-included marking rarely changes the warning day (<=5%); liquidation level reached within 90 days by <=5% of entry cohorts.
方法: Entry cohorts every symbol-day with spot+premium data and full 90d forward window; daily-high scan; warn 1.4x / liquidation 1.5x entry; 50/50 split on entry date (2023-05-14). Overlapping cohorts correlated.
エントリー期間: 2020-01-01..2026-09-20

| 区間 | コホート | 警告到達 | 清算水準到達 | 清算到達率 | 警告リード≥1日 | リード中央値(日) | ベーシスで警告日変化 |
|---|---|---|---|---|---|---|---|
| train | 6841 | 3274 | 2658 | 38.854% | 65.16% | 1.0 | 14.875% |
| test | 7350 | 2582 | 1999 | 27.197% | 77.14% | 2 | 5.074% |

銘柄別 清算到達率（test）: BTCUSDT 17.143%, ETHUSDT 27.347%, SOLUSDT 41.714%, BNBUSDT 18.612%, XRPUSDT 27.755%, DOGEUSDT 30.612%

## 事前登録基準の判定

- ❌ test: >=90% of liquidation-level cohorts warned (spot-only) >=1 day before
- ❌ test: basis-included warning day differs in <=5% of warned cohorts
- ❌ train: warning-lead and basis criteria also hold
- ❌ test: <=5% of entry cohorts reach liquidation level within 90 days

**判定: 警告/証拠金設計に課題あり（ライブFは今日不変、次サイクルで対策を検証）**

採否の最終記録は docs/research_cycle.md のサイクル #16。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
