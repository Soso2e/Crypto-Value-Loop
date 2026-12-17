# 研究サイクル #14 検証結果（2026-12-17）: Fベーシス=0モデルの妥当性

生成: 2026-12-17 13:10 UTC
仮説: Including daily basis mark (-notional*dPremium) does not materially change always-on carry: net>0 both halves, max DD <=5% (half the 10% halt), |basis PnL| <= 50% of funding in test.
方法: 6 symbols, capital 10,000, notional=capital/1.5/6, round-trip fee 0.3%; funding archive + premiumIndexKlines 1d archive, 50/50 chronological split (2023-06-19), cold start per half.

| 区間 | 期間 | 純利益(fundingのみ) | 最大DD(fundingのみ) | 純利益(ベーシス込み) | 最大DD(ベーシス込み) | funding | ベーシス損益 | 手数料 | 最悪日 |
|---|---|---|---|---|---|---|---|---|---|
| train | 2020-01-01..2023-06-18 | 2641.49 | 4.222% | 2644.17 | 4.905% | 2661.49 | 2.68 | 20.0 | -399.73 |
| test | 2023-06-19..2026-11-30 | 1234.18 | 0.362% | 1231.23 | 0.379% | 1254.18 | -2.94 | 20.0 | -12.35 |

## 事前登録基準の判定

- ✅ test net PnL incl. basis > 0
- ✅ test max DD incl. basis <= 5%
- ✅ train net PnL incl. basis > 0 and train max DD <= 5%
- ✅ |test cumulative basis PnL| <= 50% of test funding collected

**判定: ベーシス=0モデルはhalt目的では妥当（ライブF不変）**

採否の最終記録は docs/research_cycle.md のサイクル #14。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
