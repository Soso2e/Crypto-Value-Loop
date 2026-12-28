"""Cycle #26: post-stop-loss cooldown overlay mechanics."""
import unittest

from cvl.cycle26 import COOLDOWN_MS, apply_dedup_cooldown

H = 3600 * 1000


def _t(entry, exit_, symbol="BTCUSDT", interval="15m",
       reason="signal_exit", pnl=0.0):
    return {"entry_time": entry, "exit_time": exit_, "net_pnl": pnl,
            "symbol": symbol, "interval": interval,
            "exit_reason": reason}


class TestCooldown(unittest.TestCase):
    def test_blocks_same_symbol_reentry_within_4h_after_stop(self):
        trades = [
            _t(0, 1 * H, reason="stop_loss"),
            _t(1 * H, 2 * H),                      # immediate re-entry
            _t(4 * H, 5 * H),                      # 3h after stop exit
            _t(5 * H, 6 * H),                      # exactly 4h: allowed
        ]
        accepted = apply_dedup_cooldown(trades)
        self.assertEqual([t["entry_time"] for t in accepted],
                         [0, 5 * H])

    def test_signal_exit_does_not_trigger_cooldown(self):
        trades = [_t(0, 1 * H, reason="signal_exit"),
                  _t(1 * H, 2 * H)]
        self.assertEqual(len(apply_dedup_cooldown(trades)), 2)

    def test_other_symbol_unaffected(self):
        trades = [_t(0, 1 * H, reason="stop_loss"),
                  _t(1 * H, 2 * H, symbol="ETHUSDT")]
        self.assertEqual(len(apply_dedup_cooldown(trades)), 2)

    def test_dedup_still_applies_across_intervals(self):
        trades = [_t(0, 10 * H, interval="15m"),
                  _t(1 * H, 2 * H, interval="1h")]
        self.assertEqual(len(apply_dedup_cooldown(trades)), 1)

    def test_blocked_trade_cannot_trigger_cooldown(self):
        # Second trade is dedup-blocked (overlaps first); its
        # stop_loss exit must not cool down the third trade, which
        # enters after the first (signal_exit) closes.
        trades = [
            _t(0, 2 * H, reason="signal_exit"),
            _t(1 * H, 3 * H, interval="1h", reason="stop_loss"),
            _t(2 * H, 3 * H),
        ]
        accepted = apply_dedup_cooldown(trades)
        self.assertEqual([t["entry_time"] for t in accepted],
                         [0, 2 * H])

    def test_cooldown_constant_is_4h(self):
        self.assertEqual(COOLDOWN_MS, 4 * H)


if __name__ == "__main__":
    unittest.main()
