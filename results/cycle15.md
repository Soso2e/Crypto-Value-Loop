# 研究サイクル #15 検証結果（2026-12-18）: D/E構成選択のPBO/CSCV

生成: 2026-12-18 13:03 UTC
仮説: Selecting among the six already-tested D/E configurations (cycles #4-#13) is not mostly overfitting: the IS-best stays above the OOS median (PBO <= 0.30).
方法: each config once over the full common daily period (single 10,000 USDT account, 200-day warmup, gate v2, fee 0.1%/side, slippage floor 5bp, next-open fills, 20% catastrophe stop); daily equity returns -> CSCV with S=16 contiguous blocks, all C(16,8) splits, Sharpe ranking

| 構成 | 純利益 | 取引 | 最大DD | Sharpe(年率) | IS最良頻度 |
|---|---|---|---|---|---|
| D_base | 57885.41 | 394 | 39.6% | 1.0637 | 0.8% |
| D_grosscap60 | 23467.09 | 322 | 38.9% | 0.8267 | 0.7% |
| E_base | 86478.95 | 327 | 28.4% | 1.5122 | 13.2% |
| E_sma200 | 72780.05 | 208 | 22.3% | 1.5587 | 36.7% |
| E_taper | 52570.4 | 327 | 20.7% | 1.5528 | 23.8% |
| E_taper_funding_block | 48758.82 | 321 | 20.2% | 1.5512 | 24.8% |

CSCV: S=16ブロック、12870分割、2119日分リターン
- **PBO = 0.760**（0.5=コイン投げ水準）
- IS最良のOOS順位パーセンタイル平均 omega = 0.444
- IS最良のOOS Sharpe（年率）中央値 = 1.4404
- Sharpe劣化（IS-OOS、年率）中央値 = 0.2162

## 事前登録基準の判定

- ❌ PBO <= 0.30 (vs 0.5 coin-flip level)
- ✅ median OOS annualised Sharpe of IS-best > 0
- ❌ mean OOS rank percentile (omega) of IS-best >= 0.60

**判定: 構成選択は過学習主体の疑いが強い（ライブ不変、D/Eの優劣は前方データで決める）**

留保: configs were designed/selected on this same history; CSCV prices selection among them, it is not untouched data. N=6 configs makes OOS rank coarse. D/E have zero live trades; forward data still decides.
採否の最終記録は docs/research_cycle.md のサイクル #15。
本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
実資金は一切使っていない（ペーパー専用）。
