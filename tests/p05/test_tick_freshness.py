"""Synthetic Q04 freshness checks; no broker or order side effects."""
import unittest

from adapters.market_data.tick_order import TickDecision, TickOrderGate


class TickFreshnessTests(unittest.TestCase):
    def test_uninitialized_and_invalid_clock_fail_closed(self):
        gate = TickOrderGate(max_age_ns=10)
        self.assertEqual(gate.freshness(now_ns=0), TickDecision.INVALID)
        self.assertEqual(gate.inspect(sequence=1, event_ns=100, now_ns=101), TickDecision.ACCEPT)
        for now in (-1, True, 100):
            self.assertEqual(gate.freshness(now_ns=now), TickDecision.INVALID)
        self.assertEqual(gate.last_sequence, 1)

    def test_accepted_tick_expires_without_new_tick(self):
        gate = TickOrderGate(max_age_ns=10)
        self.assertEqual(gate.inspect(sequence=1, event_ns=100, now_ns=101), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=110), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=111), TickDecision.STALE)
        self.assertEqual((gate.last_sequence, gate.last_event_ns, gate.last_now_ns), (1, 100, 101))
        self.assertEqual(gate.inspect(sequence=2, event_ns=112, now_ns=113), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=113), TickDecision.ACCEPT)


if __name__ == "__main__":
    unittest.main()
