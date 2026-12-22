# 研究サイクル #20 検証結果（2026-12-22）: E+F 50/50合算

生成: 2026-12-22 13:03 UTC
仮説: Static 50/50 E+F (no rebalancing) beats the dilution baseline 50% E + 50% cash on Sharpe in both halves, without worse test drawdown; |corr(E,F)| < 0.30 in test.
方法: E: cycle #5/#8 engine, live-e2 params (DD taper 5%/x0.5), 200d warmup per segment; F: cycle #10 always-on carry (notional capital/1.5/6, 0.15% fee per side), daily UTC marks; combo = 0.5E + 0.5F, dilution = 0.5E + 5,000 cash

## train（2021-02-27 〜 2023-10-05、951日、E取引137、corr(E,F)=0.1247）

| 構成 | 純利益 | 最大DD | Sharpe(年率) |
|---|---|---|---|
| E_alone | 18325.8 | 20.7% | 1.6952 |
| F_alone | 1042.6 | 4.8% | 2.6691 |
| combo_50_50 | 9684.2 | 14.9% | 1.622 |
| dilution_E50_cash | 9162.9 | 15.6% | 1.5289 |

## test（2023-10-06 〜 2026-11-30、1152日、E取引193、corr(E,F)=0.129）

| 構成 | 純利益 | 最大DD | Sharpe(年率) |
|---|---|---|---|
| E_alone | 15711.78 | 16.6% | 1.5596 |
| F_alone | 1186.77 | 0.4% | 10.8284 |
| combo_50_50 | 8449.27 | 11.8% | 1.5327 |
| dilution_E50_cash | 7855.89 | 12.4% | 1.4324 |

## 事前登録基準の判定

- ✅ test Sharpe combo > 50% E + 50% cash
- ✅ test max DD combo <= 50% E + 50% cash
- ✅ train Sharpe combo > 50% E + 50% cash
- ✅ test net PnL combo > 50% E + 50% cash
- ✅ |corr(E, F) daily returns| in test < 0.30

**判定: E+F合算は希釈ベースラインを上回る（ライブ配分は不変、提案材料のみ）**

留保: F model ignores basis/liquidation/margin top-ups (#14/#16/#17): combo drawdown is a lower bound. E and F were designed/selected on this same history (#15 PBO 0.76), so this is not untouched data. Live allocation unchanged regardless: allocation is the user's decision.
採否の最終記録は docs/research_cycle.md のサイクル #20。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
