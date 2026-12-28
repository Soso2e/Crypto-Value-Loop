# 研究サイクル #26 検証結果（2026-12-28）: B stop_loss後クールダウン＋dedup併用cap3診断

生成: 2026-12-28 13:06 UTC
方法: B live defaults; gate v2; common calendar window 2026-10-03 16:00 UTC .. 2026-12-28 13:06 UTC, split at calendar midpoint 2026-11-15 14:33 UTC; trades assigned to halves by entry_time; baseline = same-symbol dedup overlay (live-v3); H1 = dedup + 4h post-stop-loss same-symbol cooldown; H2 = dedup + concurrent cap 3 (diagnostic only); fee 0.1%/side + slippage proxy; next-bar-open fills

stream: {'signals': 1504, 'rejections': 368, 'low_liquidity_rejections': 368}

## H1 B post-stop-loss cooldown 4h (vs dedup baseline)

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(dedup) train | 450 | 42.2% | -4103.17 | -9.12 | 6 | -784.96 |
| cooldown train | 397 | 42.1% | -3702.33 | -9.33 | 6 | -591.29 |
|   blocked train | 58 | 44.8% | -454.39 | -7.83 | 6 | -262.92 |
| baseline(dedup) test | 421 | 51.5% | -2968.27 | -7.05 | 6 | -1707.96 |
| cooldown test | 342 | 54.4% | -1952.73 | -5.71 | 6 | -658.0 |
|   blocked test | 83 | 37.4% | -1218.66 | -14.68 | 6 | -1093.84 |

H1判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': True}, 'adopt': False}

## H2 B cap3 on dedup (diagnostic only)

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline(dedup) train | 450 | 42.2% | -4103.17 | -9.12 | 6 | -784.96 |
| cap3+dedup train | 294 | 40.5% | -2856.54 | -9.72 | 3 | -434.92 |
|   blocked train | 162 | 45.7% | -1334.65 | -8.24 | 4 | -382.79 |
| baseline(dedup) test | 421 | 51.5% | -2968.27 | -7.05 | 6 | -1707.96 |
| cap3+dedup test | 301 | 49.8% | -2588.82 | -8.6 | 3 | -1631.45 |
|   blocked test | 124 | 55.6% | -443.24 | -3.57 | 3 | -418.56 |

H2判定（診断のみ）: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': False, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': True}, 'adopt': False}
