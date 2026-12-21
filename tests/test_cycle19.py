"""Cycle #19: D/E cold-start waiting-time mechanics."""
import unittest

from cvl.cycle19 import (no_signal_spells, percentile, wait_summary,
                         waiting_times)


class TestWaitingTimes(unittest.TestCase):
    def test_signal_on_start_day_is_zero(self):
        sig = [False, True, False, True]
        self.assertEqual(waiting_times(sig, [1, 3]), [0, 0])

    def test_counts_days_to_next_signal(self):
        sig = [False, False, False, True, False]
        self.assertEqual(waiting_times(sig, [0, 1, 2]), [3, 2, 1])

    def test_starts_without_later_signal_dropped(self):
        sig = [True, False, False]
        self.assertEqual(waiting_times(sig, [0, 1, 2]), [0])

    def test_out_of_range_starts_ignored(self):
        self.assertEqual(waiting_times([True], [-1, 5]), [])


class TestPercentile(unittest.TestCase):
    def test_nearest_rank(self):
        values = list(range(1, 101))
        self.assertEqual(percentile(values, 0.90), 90.0)
        self.assertEqual(percentile(values, 0.50), 50.0)
        self.assertEqual(percentile(values, 0.95), 95.0)

    def test_empty_is_none(self):
        self.assertIsNone(percentile([], 0.9))


class TestWaitSummary(unittest.TestCase):
    def test_shares(self):
        s = wait_summary([0, 0, 5, 20], live_wait=10)
        self.assertEqual(s["starts"], 4)
        self.assertEqual(s["share_zero_wait"], 0.5)
        self.assertEqual(s["share_waiting_longer_than_live"], 0.25)
        self.assertEqual(s["max_days"], 20)


class TestNoSignalSpells(unittest.TestCase):
    def test_completed_spells_only(self):
        # warmup=0: spells of 2 and 1 completed; trailing 3 excluded
        sig = [True, False, False, True, False, True,
               False, False, False]
        self.assertEqual(no_signal_spells(sig, warmup=0), [2, 1])

    def test_warmup_skipped(self):
        sig = [False, False, True, False, True]
        self.assertEqual(no_signal_spells(sig, warmup=2), [1])


if __name__ == "__main__":
    unittest.main()
