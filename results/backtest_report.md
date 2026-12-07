# STEP 2 バックテスト結果レポート

生成: 2026-12-07 05:59 UTC / 手数料率（片道）: 0.001 （仮説: Binance 現物 taker 0.1%）/ スリッページ上限: 0.019 （参考事例由来の未検証仮説）
時系列分割: 前半 50% = train（パラメータ調整専用）/ 後半 = test（未使用・最終評価）。約定はシグナル翌足の始値。

## 戦略別サマリー（全銘柄・全時間軸の合算、test は未使用データ）

| 戦略 | train 純利益 | train 取引 | test 純利益 | test 取引 | test 勝率 | test 期待値/取引 | test 最大DD | test 最大連敗 | test 手数料 | test シグナル | test ゲート除外 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A_momentum_breakout | -448.72 | 291 | -2879.05 | 284 | 27.8% | -10.14 | 7.29% | 17 | 975.90 | 373 | 89 |
| B_mean_reversion | -437.7 | 321 | -4715.41 | 436 | 46.3% | -10.82 | 7.65% | 10 | 1475.35 | 647 | 211 |
| C_ma_cross | -977.26 | 340 | -2661.49 | 382 | 25.4% | -6.97 | 6.74% | 15 | 1308.06 | 595 | 213 |

## 銘柄×時間軸×戦略（適性）

| 銘柄 | 時間軸 | 戦略 | 採用パラメータ | train 純利益 | test 純利益 | test 取引 | test 勝率 | test 最大DD |
|---|---|---|---|---|---|---|---|---|
| BTCUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 12, "volume_surge_ratio": 1.5} | -125.71 | -376.02 | 33 | 18.2% | 4.65% |
| BTCUSDT | 15m | B_mean_reversion | {"window": 20, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -183.83 | -589.54 | 47 | 40.4% | 6.44% |
| BTCUSDT | 15m | C_ma_cross | {"short": 20, "long": 50} | -222.89 | -143.92 | 31 | 22.6% | 3.05% |
| BTCUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 2.0} | -86.52 | -282.38 | 26 | 26.9% | 3.07% |
| BTCUSDT | 1h | B_mean_reversion | {"window": 20, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -49.39 | -540.08 | 38 | 42.1% | 5.73% |
| BTCUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | -136.28 | -263.94 | 35 | 25.7% | 4.25% |
| ETHUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 48, "volume_surge_ratio": 2.0} | -29.77 | -212.84 | 14 | 14.3% | 2.13% |
| ETHUSDT | 15m | B_mean_reversion | {"window": 14, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -321.17 | -706.08 | 52 | 48.1% | 7.06% |
| ETHUSDT | 15m | C_ma_cross | {"short": 20, "long": 50} | -260.81 | -426.46 | 33 | 21.2% | 5.64% |
| ETHUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 2.0} | 87.7 | -321.94 | 28 | 21.4% | 3.66% |
| ETHUSDT | 1h | B_mean_reversion | {"window": 14, "z_entry": 1.5, "rsi_period": 14, "rsi_oversold": 35.0} | -23.59 | -631.65 | 77 | 46.8% | 7.65% |
| ETHUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | -64.89 | -373.0 | 33 | 18.2% | 5.17% |
| SOLUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 2.0} | -97.91 | -343.92 | 26 | 15.4% | 3.99% |
| SOLUSDT | 15m | B_mean_reversion | {"window": 20, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -98.22 | -418.12 | 40 | 50.0% | 4.47% |
| SOLUSDT | 15m | C_ma_cross | {"short": 5, "long": 20} | -454.09 | -591.37 | 77 | 22.1% | 6.74% |
| SOLUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 2.0} | 35.81 | -197.01 | 31 | 35.5% | 3.61% |
| SOLUSDT | 1h | B_mean_reversion | {"window": 14, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | 119.47 | -439.46 | 33 | 45.5% | 4.50% |
| SOLUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | 294.7 | 3.3 | 29 | 44.8% | 3.87% |
| BNBUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 12, "volume_surge_ratio": 2.0} | -41.68 | -111.67 | 9 | 33.3% | 1.53% |
| BNBUSDT | 15m | B_mean_reversion | {"window": 30, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | 46.54 | -145.97 | 14 | 42.9% | 2.30% |
| BNBUSDT | 15m | C_ma_cross | {"short": 5, "long": 20} | -62.79 | -124.01 | 23 | 26.1% | 1.43% |
| BNBUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 1.3} | 21.64 | -341.88 | 38 | 28.9% | 4.95% |
| BNBUSDT | 1h | B_mean_reversion | {"window": 14, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | 145.95 | -149.53 | 33 | 57.6% | 2.62% |
| BNBUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | 327.23 | -205.73 | 34 | 26.5% | 3.43% |
| XRPUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 48, "volume_surge_ratio": 2.0} | -233.33 | -55.03 | 8 | 37.5% | 0.92% |
| XRPUSDT | 15m | B_mean_reversion | {"window": 14, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -67.08 | -147.93 | 24 | 58.3% | 2.09% |
| XRPUSDT | 15m | C_ma_cross | {"short": 20, "long": 50} | -203.52 | -130.74 | 17 | 23.5% | 2.79% |
| XRPUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 12, "volume_surge_ratio": 1.3} | 86.79 | -384.51 | 51 | 33.3% | 7.29% |
| XRPUSDT | 1h | B_mean_reversion | {"window": 14, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -57.56 | -372.78 | 34 | 41.2% | 3.80% |
| XRPUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | 37.93 | -228.77 | 35 | 22.9% | 4.10% |
| DOGEUSDT | 15m | A_momentum_breakout | {"breakout_lookback": 24, "volume_surge_ratio": 1.5} | -22.06 | 0 | 0 | 0.0% | 0.00% |
| DOGEUSDT | 15m | B_mean_reversion | {"window": 30, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | 100.11 | -126.69 | 7 | 28.6% | 2.06% |
| DOGEUSDT | 15m | C_ma_cross | {"short": 5, "long": 20} | -63.71 | -99.99 | 7 | 14.3% | 1.32% |
| DOGEUSDT | 1h | A_momentum_breakout | {"breakout_lookback": 48, "volume_surge_ratio": 1.3} | -43.68 | -251.85 | 20 | 45.0% | 3.31% |
| DOGEUSDT | 1h | B_mean_reversion | {"window": 30, "z_entry": 2.5, "rsi_period": 14, "rsi_oversold": 35.0} | -48.93 | -447.58 | 37 | 43.2% | 5.26% |
| DOGEUSDT | 1h | C_ma_cross | {"short": 20, "long": 50} | -168.14 | -76.86 | 28 | 35.7% | 3.91% |

## データ

- BTCUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- BTCUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）
- ETHUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- ETHUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）
- SOLUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- SOLUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）
- BNBUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- BNBUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）
- XRPUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- XRPUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）
- DOGEUSDT/15m: 6199 本 （2026-10-03 16:00 UTC .. 2026-12-07 05:30 UTC、分割点 2026-11-04 22:45 UTC、train 3099 / test 3100）
- DOGEUSDT/1h: 5199 本 （2026-05-04 14:00 UTC .. 2026-12-07 04:00 UTC、分割点 2026-08-20 21:00 UTC、train 2599 / test 2600）

## 見送り（リスクゲート除外）分析

test 期間にシグナルが出たがリスクゲートで除外された候補: 513 件
- low_liquidity: 513 件
- 除外の内訳 DOGEUSDT/15m: 225 件
- 除外の内訳 BNBUSDT/15m: 179 件
- 除外の内訳 XRPUSDT/15m: 49 件
- 除外の内訳 SOLUSDT/15m: 38 件
- 除外の内訳 DOGEUSDT/1h: 22 件
- 所見: 除外はすべて low_liquidity。STEP 1 の閾値 min_avg_quote_volume=1,000,000 は1h 足前提の値で、15m 足では1本あたり出来高が構造的に小さく、DOGE/BNB/XRP の 15m を系統的に除外している。閾値の時間軸正規化は STEP 3 の検討課題。

## 損失取引の分析（test）

- BTCUSDT/15m A_momentum_breakout: 損失取引 27 件（stop_loss: 4件 計-229.28 USDT, time_exit: 2件 計-15.3 USDT, volume_drop_exit: 21件 計-276.18 USDT）
- BTCUSDT/15m B_mean_reversion: 損失取引 28 件（signal_exit: 15件 計-171.38 USDT, stop_loss: 13件 計-719.08 USDT）
- BTCUSDT/15m C_ma_cross: 損失取引 24 件（signal_exit: 23件 計-333.67 USDT, stop_loss: 1件 計-66.4 USDT）
- BTCUSDT/1h A_momentum_breakout: 損失取引 19 件（stop_loss: 3件 計-168.26 USDT, time_exit: 4件 計-110.44 USDT, volume_drop_exit: 12件 計-195.38 USDT）
- BTCUSDT/1h B_mean_reversion: 損失取引 22 件（signal_exit: 8件 計-52.19 USDT, stop_loss: 14件 計-715.15 USDT）
- BTCUSDT/1h C_ma_cross: 損失取引 26 件（signal_exit: 26件 計-746.73 USDT）
- ETHUSDT/15m A_momentum_breakout: 損失取引 12 件（volume_drop_exit: 12件 計-219.92 USDT）
- ETHUSDT/15m B_mean_reversion: 損失取引 27 件（signal_exit: 12件 計-95.5 USDT, stop_loss: 15件 計-822.08 USDT）
- ETHUSDT/15m C_ma_cross: 損失取引 26 件（signal_exit: 24件 計-492.65 USDT, stop_loss: 2件 計-142.88 USDT）
- ETHUSDT/1h A_momentum_breakout: 損失取引 22 件（stop_loss: 5件 計-283.26 USDT, time_exit: 1件 計-36.3 USDT, volume_drop_exit: 16件 計-232.57 USDT）
- ETHUSDT/1h B_mean_reversion: 損失取引 41 件（signal_exit: 17件 計-163.14 USDT, stop_loss: 24件 計-1229.47 USDT）
- ETHUSDT/1h C_ma_cross: 損失取引 27 件（signal_exit: 24件 計-574.12 USDT, stop_loss: 2件 計-143.1 USDT, time_exit: 1件 計-10.51 USDT）
- SOLUSDT/15m A_momentum_breakout: 損失取引 22 件（stop_loss: 3件 計-174.08 USDT, volume_drop_exit: 19件 計-228.36 USDT）
- SOLUSDT/15m B_mean_reversion: 損失取引 20 件（signal_exit: 7件 計-46.61 USDT, stop_loss: 13件 計-726.4 USDT）
- SOLUSDT/15m C_ma_cross: 損失取引 60 件（end_of_data: 1件 計-1.98 USDT, signal_exit: 59件 計-1031.43 USDT）
- SOLUSDT/1h A_momentum_breakout: 損失取引 20 件（stop_loss: 7件 計-377.0 USDT, time_exit: 2件 計-27.03 USDT, volume_drop_exit: 11件 計-196.04 USDT）
- SOLUSDT/1h B_mean_reversion: 損失取引 18 件（signal_exit: 4件 計-48.38 USDT, stop_loss: 14件 計-734.4 USDT）
- SOLUSDT/1h C_ma_cross: 損失取引 16 件（signal_exit: 11件 計-325.46 USDT, stop_loss: 4件 計-296.03 USDT, time_exit: 1件 計-43.31 USDT）
- BNBUSDT/15m A_momentum_breakout: 損失取引 6 件（stop_loss: 1件 計-54.63 USDT, volume_drop_exit: 5件 計-107.58 USDT）
- BNBUSDT/15m B_mean_reversion: 損失取引 8 件（signal_exit: 3件 計-40.78 USDT, stop_loss: 5件 計-273.39 USDT）
- BNBUSDT/15m C_ma_cross: 損失取引 17 件（signal_exit: 17件 計-260.32 USDT）
- BNBUSDT/1h A_momentum_breakout: 損失取引 27 件（stop_loss: 5件 計-283.06 USDT, volume_drop_exit: 22件 計-326.13 USDT）
- BNBUSDT/1h B_mean_reversion: 損失取引 14 件（signal_exit: 6件 計-84.36 USDT, stop_loss: 8件 計-428.24 USDT）
- BNBUSDT/1h C_ma_cross: 損失取引 25 件（signal_exit: 22件 計-542.89 USDT, time_exit: 3件 計-32.83 USDT）
- XRPUSDT/15m A_momentum_breakout: 損失取引 5 件（stop_loss: 1件 計-57.74 USDT, volume_drop_exit: 4件 計-39.31 USDT）
- XRPUSDT/15m B_mean_reversion: 損失取引 10 件（signal_exit: 5件 計-60.96 USDT, stop_loss: 5件 計-276.42 USDT）
- XRPUSDT/15m C_ma_cross: 損失取引 13 件（end_of_data: 1件 計-1.87 USDT, signal_exit: 10件 計-246.53 USDT, stop_loss: 2件 計-142.05 USDT）
- XRPUSDT/1h A_momentum_breakout: 損失取引 34 件（stop_loss: 15件 計-763.49 USDT, time_exit: 1件 計-14.35 USDT, volume_drop_exit: 18件 計-338.65 USDT）
- XRPUSDT/1h B_mean_reversion: 損失取引 20 件（signal_exit: 8件 計-76.84 USDT, stop_loss: 12件 計-629.19 USDT）
- XRPUSDT/1h C_ma_cross: 損失取引 27 件（signal_exit: 22件 計-477.17 USDT, stop_loss: 5件 計-357.08 USDT）
- DOGEUSDT/15m B_mean_reversion: 損失取引 5 件（signal_exit: 1件 計-1.85 USDT, stop_loss: 4件 計-195.78 USDT）
- DOGEUSDT/15m C_ma_cross: 損失取引 6 件（signal_exit: 6件 計-102.78 USDT）
- DOGEUSDT/1h A_momentum_breakout: 損失取引 11 件（stop_loss: 7件 計-372.53 USDT, volume_drop_exit: 4件 計-68.02 USDT）
- DOGEUSDT/1h B_mean_reversion: 損失取引 21 件（signal_exit: 1件 計-0.88 USDT, stop_loss: 20件 計-1013.9 USDT）
- DOGEUSDT/1h C_ma_cross: 損失取引 18 件（signal_exit: 12件 計-317.58 USDT, stop_loss: 6件 計-427.35 USDT）

## 過学習の所見

- A_momentum_breakout: train 純利益 -448.72 → test 純利益 -2879.05（差 2430.33）。train で選んだパラメータを test で凍結評価した結果であり、train 優位が大きい場合は過学習の兆候として扱う。
- B_mean_reversion: train 純利益 -437.7 → test 純利益 -4715.41（差 4277.71）。train で選んだパラメータを test で凍結評価した結果であり、train 優位が大きい場合は過学習の兆候として扱う。
- C_ma_cross: train 純利益 -977.26 → test 純利益 -2661.49（差 1684.23）。train で選んだパラメータを test で凍結評価した結果であり、train 優位が大きい場合は過学習の兆候として扱う。

## 注意

- 本結果は過去データに対する仮想検証であり、将来の収益を保証しない。
- スリッページは出来高連動プロキシ＋下限値による推定であり、実板情報ではない。
- 実資金は一切使っていない（ペーパー専用）。
