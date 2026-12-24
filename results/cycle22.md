# 研究サイクル #22 検証結果（2026-12-24）: 15分足の評価漏れとFジャックナイフ

生成: 2026-12-24 13:03 UTC
方法: H1: A live-v4 params + cap3 overlay, B live defaults; gate v2; 50/50 split per series; stride-2 decision bars on 15m only, phases 0/1 averaged, 1h full; H2: cycle #10 always-on carry drop-one jackknife, per-symbol notional unchanged, cycle #10 split

## H1 ケイデンス（stride2、位相平均）

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時 | 最悪24h |
|---|---|---|---|---|---|---|
| A full train | 254 | 30.7% | -1384.28 | -5.45 | 3 | -167.62 |
| A stride2avg train | 218.0 | 32.0% | -1131.67 | -5.17 | 3.0 | -155.27 |
| A full test | 196 | 28.1% | -1484.84 | -7.58 | 3 | -136.45 |
| A stride2avg test | 158.5 | 27.0% | -1267.75 | -7.96 | 3.0 | -166.63 |
| B full train | 709 | 48.2% | -4631.24 | -6.53 | 6 | -527.67 |
| B stride2avg train | 633.0 | 48.0% | -4018.04 | -6.36 | 6.0 | -527.67 |
| B full test | 773 | 49.2% | -7319.07 | -9.47 | 12 | -2253.05 |
| B stride2avg test | 695.5 | 49.0% | -6628.67 | -9.54 | 12.0 | -1927.88 |

H1判定: {'checks': {'A_train_full_expectancy_higher': False, 'A_test_full_expectancy_higher': True, 'B_train_full_expectancy_higher': False, 'B_test_full_expectancy_higher': True}, 'missed_bars_material_cost': False, 'live_change_today': False, 'note': 'pass only licenses a user proposal; catch-up evaluation changes fill semantics'}

## H2 F drop-one ジャックナイフ

| 除外 | train純利益 | test純利益 | test最大DD% |
|---|---|---|---|
| なし（6銘柄） | 2645.73 | 1234.52 | 0.365 |
| BTCUSDT | 2035.05 | 962.31 | 0.362 |
| ETHUSDT | 1880.51 | 961.95 | 0.329 |
| SOLUSDT | 2815.7 | 1050.45 | 0.201 |
| BNBUSDT | 2596.85 | 1288.27 | 0.359 |
| XRPUSDT | 1816.17 | 970.98 | 0.272 |
| DOGEUSDT | 2084.37 | 938.66 | 0.335 |

H2判定: {'checks': {'all_drop_one_train_positive': True, 'all_drop_one_test_positive': True, 'worst_drop_one_test_at_least_half_of_full': True}, 'robust': True, 'worst_drop_one_test_net': 938.66, 'live_change_today': False}
