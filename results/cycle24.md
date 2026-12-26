# 研究サイクル #24 検証結果（2026-12-26）: 同銘柄重複禁止（B / A上限3併用）

生成: 2026-12-26 13:02 UTC
方法: H1: B live defaults, variant = same-symbol dedup overlay; H2: A live-v4 params, baseline = cap3, variant = cap3 + same-symbol dedup simultaneous; gate v2; 50/50 split per series; fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 B same-symbol dedup

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline train | 730 | 48.2% | -4735.08 | -6.49 | 6 | -527.67 |
| dedup train | 730 | 48.2% | -4735.08 | -6.49 | 6 | -527.67 |
|   blocked train | 0 | 0.0% | 0 | 0.0 | 0 | 0.0 |
| baseline test | 764 | 49.5% | -6857.57 | -8.98 | 12 | -2266.23 |
| dedup test | 665 | 50.4% | -5247.71 | -7.89 | 6 | -1802.67 |
|   blocked test | 99 | 43.4% | -1609.86 | -16.26 | 6 | -655.96 |

H1判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': False}, 'adopt': False}

## H2 A cap3 + same-symbol dedup

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| cap3 train | 254 | 30.7% | -1417.62 | -5.58 | 3 | -167.62 |
| cap3+dedup train | 254 | 30.7% | -1417.62 | -5.58 | 3 | -167.62 |
|   blocked train | 0 | 0.0% | 0 | 0.0 | 0 | 0.0 |
| cap3 test | 201 | 28.9% | -1396.66 | -6.95 | 3 | -137.17 |
| cap3+dedup test | 198 | 28.3% | -1484.04 | -7.5 | 3 | -137.17 |
|   blocked test | 7 | 28.6% | -60.02 | -8.57 | 2 | -62.65 |

H2判定: {'checks': {'test_pnl_improves': False, 'test_expectancy_improves': False, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': False}, 'adopt': False}
