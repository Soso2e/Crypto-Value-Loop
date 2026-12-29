# 研究サイクル #27 検証結果（2026-12-29）: Aブレイク伸び上限1%＋B上向き足確認

生成: 2026-12-29 13:03 UTC
方法: gate v2; common calendar window 2026-10-03 16:00 UTC .. 2026-12-29 13:03 UTC, split at calendar midpoint 2026-11-16 02:31 UTC; trades assigned to halves by entry_time; H1 A live params (volume_persistence=1) + cap3 overlay vs + max_breakout_extension_pct=0.01; H2 B live defaults + dedup overlay vs + require_uptick; fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 A breakout-extension cap 1% (vs cap3 baseline)

stream baseline: {'signals': 442, 'rejections': 70, 'low_liquidity_rejections': 70} / variant: {'signals': 403, 'rejections': 58, 'low_liquidity_rejections': 58}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(cap3) train | 124 | 21.8% | -1409.71 | -11.37 | 3 | -167.62 |
| variant train | 124 | 21.8% | -1410.2 | -11.37 | 3 | -167.62 |
| baseline(cap3) test | 125 | 32.0% | -695.15 | -5.56 | 3 | -130.5 |
| variant test | 120 | 30.8% | -617.59 | -5.15 | 3 | -131.31 |

判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': False}, 'adopt': False}

## H2 B uptick confirmation (vs dedup baseline)

stream baseline: {'signals': 1517, 'rejections': 377, 'low_liquidity_rejections': 377} / variant: {'signals': 349, 'rejections': 32, 'low_liquidity_rejections': 32}

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(dedup) train | 454 | 42.5% | -4081.79 | -8.99 | 6 | -784.96 |
| variant train | 154 | 42.9% | -1606.02 | -10.43 | 6 | -434.53 |
| baseline(dedup) test | 421 | 50.8% | -3038.58 | -7.22 | 6 | -1707.96 |
| variant test | 134 | 49.2% | -912.01 | -6.81 | 6 | -378.88 |

判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': False, 'train_expectancy_improves': False, 'train_pnl_improves': True}, 'adopt': False}
