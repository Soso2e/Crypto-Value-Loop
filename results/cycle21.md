# 研究サイクル #21 検証結果（2026-12-23）: A同時建玉上限と流動性ゲート反実仮想

生成: 2026-12-23 13:02 UTC
方法: A live-v3 params (volume_persistence=1) fixed; gate v2; 50/50 split per series; fee 0.1%/side + slippage proxy; next-bar-open fills; H1 cap=3 chronological overlay on baseline stream; H2 min_avg_quote_volume=0 re-run

| 区分 | 取引 | 勝率 | 純利益 | 1取引あたり | 最大同時建玉 | 最悪24h実現損益 |
|---|---|---|---|---|---|---|
| baseline train | 324 | 29.3% | -1942.65 | -6.0 | 6 | -197.65 |
| cap=3 train | 252 | 30.9% | -1345.43 | -5.34 | 3 | -167.62 |
| liquidity-off train | 334 | 29.0% | -2163.74 | -6.48 | 6 | -238.51 |
| baseline test | 265 | 26.8% | -2515.17 | -9.49 | 8 | -254.68 |
| cap=3 test | 193 | 27.5% | -1552.39 | -8.04 | 3 | -136.49 |
| liquidity-off test | 295 | 27.5% | -2576.69 | -8.73 | 11 | -254.68 |

baseline signals/rejections: {'train': {'signals': 342, 'rejections': 18, 'low_liquidity_rejections': 18}, 'test': {'signals': 314, 'rejections': 49, 'low_liquidity_rejections': 49}}
liquidity-off signals/rejections: {'train': {'signals': 334, 'rejections': 0, 'low_liquidity_rejections': 0}, 'test': {'signals': 295, 'rejections': 0, 'low_liquidity_rejections': 0}}
事前登録基準: {'cap': {'checks': {'test_pnl_improves': True, 'test_expectancy_improves': True, 'test_trades_at_least_half': True, 'train_expectancy_improves': True}, 'adopt': True}, 'liquidity_gate_off': {'checks': {'test_pnl_improves': False, 'test_expectancy_improves': True, 'train_pnl_improves': False, 'train_expectancy_improves': False}, 'passes': False, 'live_change_today': False, 'note': 'pass only licenses a user proposal; removing a safety gate is not a small change'}}
