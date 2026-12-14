# Cycle #10: funding carry routes + backtest (2026-12-15)

## Archive coverage (Binance data.binance.vision)

| symbol | settlements | first | last |
|---|---|---|---|
| BTCUSDT | 7578 | 2020-01-01 | 2026-11-30 |
| ETHUSDT | 7578 | 2020-01-01 | 2026-11-30 |
| SOLUSDT | 6883 | 2020-09-13 | 2026-11-30 |
| BNBUSDT | 7457 | 2020-02-10 | 2026-11-30 |
| XRPUSDT | 7562 | 2020-01-06 | 2026-11-30 |
| DOGEUSDT | 7004 | 2020-07-10 | 2026-11-30 |

Split (50/50): 2023-06-16

## always_on -- PASS

| segment | net PnL | max DD % | funding | fees | switches | neg/held | ann. return % |
|---|---|---|---|---|---|---|---|
| train | 2645.73 | 4.223 | 2665.73 | 20.0 | 6 | 4112/21328 | 7.03 |
| test | 1234.52 | 0.365 | 1254.52 | 20.0 | 6 | 4508/22734 | 3.42 |
| test_fees_x2 | 1214.52 | 0.365 | 1254.52 | 40.0 | 6 | 4508/22734 | 3.37 |
| full | 3900.25 | 4.223 | 3920.25 | 20.0 | 6 | 8620/44062 | 4.88 |

Criteria: 1_test_net_positive=OK, 2_test_dd_le_16_6=OK, 3_test_fees_x2_positive=OK, 4_train_net_positive=OK

## conditional_7d -- PASS

| segment | net PnL | max DD % | funding | fees | switches | neg/held | ann. return % |
|---|---|---|---|---|---|---|---|
| train | 3292.96 | 0.471 | 3756.29 | 463.33 | 275 | 1535/16163 | 8.58 |
| test | 954.97 | 1.295 | 1491.64 | 536.67 | 316 | 2432/18351 | 2.67 |
| test_fees_x2 | 418.31 | 4.077 | 1491.64 | 1073.33 | 316 | 2432/18351 | 1.19 |
| full | 4257.93 | 0.997 | 5247.93 | 990.0 | 588 | 3967/34514 | 5.26 |

Criteria: 1_test_net_positive=OK, 2_test_dd_le_16_6=OK, 3_test_fees_x2_positive=OK, 4_train_net_positive=OK

Model limits: basis change, liquidation and margin calls unmodelled; see cvl/cycle10.py docstring.
