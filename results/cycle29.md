# 研究サイクル #29 検証結果（2027-01-02）: B同時バッチ上限2＋A出来高減少exit比率0.6

生成: 2027-01-02 13:05 UTC
方法: gate v2; common calendar window 2026-10-03 16:00 UTC .. 2027-01-02 13:05 UTC, split at calendar midpoint 2026-11-18 02:32 UTC; trades assigned to halves by entry_time; H1 B dedup overlay vs + batch cap 2 per entry_time; H2 A live params + cap3 overlay vs + volume_drop_ratio 0.6 (baseline 0.4); fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 B batch cap 2 per entry_time (vs dedup baseline)

stream baseline: {'signals': 1595, 'rejections': 418, 'low_liquidity_rejections': 418}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(dedup) train | 470 | 43.8% | -3951.04 | -8.41 | 6 | -784.96 |
| variant train | 390 | 44.4% | -2934.0 | -7.52 | 6 | -558.45 |
| baseline(dedup) test | 436 | 48.4% | -3554.8 | -8.15 | 6 | -1707.96 |
| variant test | 352 | 48.3% | -2609.18 | -7.41 | 6 | -1080.93 |

判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': True, 'train_pnl_improves': True}, 'adopt': True}

## H2 A volume_drop_ratio 0.6 (vs cap3 baseline, ratio 0.4)

stream baseline: {'signals': 417, 'rejections': 66, 'low_liquidity_rejections': 66} / variant: {'signals': 444, 'rejections': 66, 'low_liquidity_rejections': 66}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(cap3) train | 123 | 22.8% | -1455.11 | -11.83 | 3 | -167.64 |
| variant train | 144 | 21.5% | -1168.59 | -8.12 | 3 | -119.63 |
| baseline(cap3) test | 116 | 34.5% | -403.32 | -3.48 | 3 | -130.48 |
| variant test | 129 | 31.0% | -627.19 | -4.86 | 3 | -141.62 |

判定: {'checks': {'test_pnl_improves': False, 'test_expectancy_improves': False, 'test_trades_at_least_half': True, 'train_expectancy_improves': True, 'train_pnl_improves': True}, 'adopt': False}
