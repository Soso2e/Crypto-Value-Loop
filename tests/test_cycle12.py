"""Cycle #12: B concurrent-position cap filter mechanics."""
import unittest

from cvl.cycle12 import apply_cap, max_concurrent, worst_24h_loss

H = 3600 * 1000


def trade(entry_h, exit_h, pnl=0.0, symbol="BTCUSDT"):
    return {"symbol": symbol, "interval": "15m",
            "entry_time": entry_h * H, "exit_time": exit_h * H,
            "net_pnl": pnl}


class TestApplyCap(unittest.TestCase):
    def test_cap_limits_concurrency(self):
        trades = [trade(0, 10), trade(1, 10), trade(2, 10), trade(3, 10)]
        accepted = apply_cap(trades, 3)
        self.assertEqual(len(accepted), 3)
        self.assertEqual(max_concurrent(accepted), 3)

    def test_entry_after_exit_is_accepted(self):
        trades = [trade(0, 5), trade(1, 5), trade(2, 5), trade(5, 9)]
        accepted = apply_cap(trades, 3)
        self.assertEqual(len(accepted), 4)

    def test_chronological_not_input_order(self):
        trades = [trade(3, 10), trade(0, 10), trade(1, 10), trade(2, 10)]
        accepted = apply_cap(trades, 3)
        self.assertEqual([t["entry_time"] for t in accepted],
                         [0, 1 * H, 2 * H])

    def test_worst_24h_loss(self):
        trades = [trade(0, 1, -100.0), trade(0, 2, -50.0),
                  trade(0, 30, -80.0)]
        self.assertEqual(worst_24h_loss(trades), -150.0)


if __name__ == "__main__":
    unittest.main()
