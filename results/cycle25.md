# 研究サイクル #25 検証結果（2026-12-27）: B同銘柄重複禁止（暦期間を揃えた分割）＋B流動性ゲート反実仮想

生成: 2026-12-27 13:02 UTC
方法: B live defaults; gate v2; common calendar window 2026-10-03 16:00 UTC .. 2026-12-27 13:02 UTC, split at calendar midpoint 2026-11-15 02:31 UTC; trades assigned to halves by entry_time; H1 dedup overlay (cycle #24 apply_filters) over whole stream; H2 min_avg_quote_volume=0 re-run; fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 B same-symbol dedup (calendar-aligned split)

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline train | 615 | 43.1% | -6023.87 | -9.79 | 12 | -1664.72 |
| dedup train | 442 | 41.6% | -4186.16 | -9.47 | 6 | -784.96 |
|   blocked train | 173 | 46.8% | -1837.71 | -10.62 | 6 | -879.76 |
| baseline test | 511 | 50.9% | -4219.17 | -8.26 | 12 | -2175.75 |
| dedup test | 421 | 52.3% | -2720.1 | -6.46 | 6 | -1707.96 |
|   blocked test | 90 | 44.4% | -1499.07 | -16.66 | 6 | -654.08 |

H1判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': True, 'train_pnl_improves': True}, 'adopt': True}

## H2 B liquidity gate off

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline train | 615 | 43.1% | -6023.87 | -9.79 | 12 | -1664.72 |
| liquidity-off train | 643 | 42.1% | -6303.29 | -9.8 | 12 | -1716.88 |
| baseline test | 511 | 50.9% | -4219.17 | -8.26 | 12 | -2175.75 |
| liquidity-off test | 609 | 50.9% | -4719.93 | -7.75 | 12 | -2160.43 |

baseline signals/rejections: {'signals': 1465, 'rejections': 339, 'low_liquidity_rejections': 339}
liquidity-off signals/rejections: {'signals': 1252, 'rejections': 0, 'low_liquidity_rejections': 0}
H2判定: {'checks': {'test_pnl_improves': False, 'test_expectancy_improves': True, 'train_pnl_improves': False, 'train_expectancy_improves': False}, 'passes': False, 'live_change_today': False, 'note': 'pass only licenses a user proposal; removing a safety gate is not a small change'}
