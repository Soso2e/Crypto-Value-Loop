# 研究サイクル #23 検証結果（2026-12-25）: A上限ブロック取引の質とB 15m限定

生成: 2026-12-25 13:02 UTC
方法: H1: A live-v4 params + cap3 overlay split into accepted/blocked; H2: B live defaults, variant = 15m trades only; gate v2; 50/50 split per series; fee 0.1%/side + slippage proxy; next-bar-open fills

## H1 A cap=3 accepted vs blocked

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| accepted train | 254 | 30.7% | -1417.62 | -5.58 | 3 | -167.62 |
| blocked train | 72 | 23.6% | -597.21 | -8.29 | 3 | -145.71 |
| accepted test | 197 | 29.4% | -1318.72 | -6.69 | 3 | -137.17 |
| blocked test | 74 | 24.3% | -884.98 | -11.96 | 5 | -174.32 |

H1判定: {'checks': {'train_blocked_expectancy_lower': True, 'train_blocked_net_negative': True, 'test_blocked_expectancy_lower': True, 'test_blocked_net_negative': True}, 'blocked_are_worse': True, 'live_change_today': False, 'note': 'cap already adopted in cycle #21; diagnostic only'}

## H2 B 15m限定

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| baseline train | 719 | 48.5% | -4625.46 | -6.43 | 6 | -527.67 |
| 15m-only train | 416 | 42.3% | -3526.87 | -8.48 | 6 | -510.39 |
|   うち1h train | 303 | 57.1% | -1098.59 | -3.63 | 6 | -527.67 |
| baseline test | 766 | 49.5% | -7204.67 | -9.41 | 12 | -2254.61 |
| 15m-only test | 409 | 53.1% | -3018.15 | -7.38 | 6 | -1430.72 |
|   うち1h test | 357 | 45.4% | -4186.52 | -11.73 | 6 | -883.94 |

H2判定: {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': False, 'train_pnl_improves': True}, 'adopt': False}
