# 研究サイクル #12 検証結果（2026-12-15）: B同時建玉上限

生成: 2026-12-15 13:04 UTC
方法: B live default_params fixed; gate v2; 50/50 split; fee 0.1%/side + slippage proxy; next-bar-open fills; single variant: concurrent-position cap=3 applied as chronological filter over baseline trade stream

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時建玉 | 最悪24h実現損益 |
|---|---|---|---|---|---|---|
| baseline train | 644 | 49.2% | -3870.57 | -6.01 | 6 | -527.67 |
| cap=3 train | 427 | 48.0% | -2945.57 | -6.9 | 3 | -382.27 |
| baseline test | 779 | 48.9% | -7776.02 | -9.98 | 12 | -2240.16 |
| cap=3 test | 435 | 49.7% | -4230.82 | -9.73 | 3 | -1605.23 |

事前登録基準: {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': False}
採否: 不採用
