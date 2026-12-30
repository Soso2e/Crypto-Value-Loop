# 研究サイクル #28 検証結果（2026-12-30）: A終値位置フィルター＋B半分回帰exit

生成: 2026-12-30 13:02 UTC
方法: gate v2; common calendar window 2026-10-03 16:00 UTC .. 2026-12-30 13:02 UTC, split at calendar midpoint 2026-11-16 14:31 UTC; trades assigned to halves by entry_time; H1 A live params (volume_persistence=1) + cap3 overlay vs + min_close_location=0.5; H2 B live defaults + dedup overlay vs + exit_z=-1.0; fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 A close-location >= 0.5 (vs cap3 baseline)

stream baseline: {'signals': 448, 'rejections': 72, 'low_liquidity_rejections': 72} / variant: {'signals': 394, 'rejections': 57, 'low_liquidity_rejections': 57}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(cap3) train | 125 | 21.6% | -1421.76 | -11.37 | 3 | -167.62 |
| variant train | 115 | 23.5% | -1291.57 | -11.23 | 3 | -167.64 |
| baseline(cap3) test | 127 | 31.5% | -701.93 | -5.53 | 3 | -130.5 |
| variant test | 112 | 32.1% | -564.74 | -5.04 | 3 | -130.48 |

判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': True, 'train_pnl_improves': True}, 'adopt': True}

## H2 B half-mean exit z >= -1.0 (vs dedup baseline)

stream baseline: {'signals': 1524, 'rejections': 380, 'low_liquidity_rejections': 380} / variant: {'signals': 1680, 'rejections': 384, 'low_liquidity_rejections': 384}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(dedup) train | 460 | 43.3% | -4024.25 | -8.75 | 6 | -784.96 |
| variant train | 538 | 34.0% | -4483.36 | -8.33 | 6 | -658.45 |
| baseline(dedup) test | 419 | 49.9% | -3093.16 | -7.38 | 6 | -1707.96 |
| variant test | 485 | 43.3% | -3194.99 | -6.59 | 6 | -1291.76 |

判定: {'checks': {'test_pnl_improves': False, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': True, 'train_pnl_improves': False}, 'adopt': False}
