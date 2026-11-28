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


    def test_zero_age_requires_exact_event_time(self):
        gate = TickOrderGate(max_age_ns=0)
        self.assertEqual(gate.inspect(sequence=1, event_ns=500, now_ns=500), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=500), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=501), TickDecision.STALE)
        self.assertEqual(gate.inspect(sequence=2, event_ns=501, now_ns=501), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=501), TickDecision.ACCEPT)

    def test_invalid_freshness_queries_cannot_advance_watermark(self):
        gate = TickOrderGate(max_age_ns=5)
        self.assertEqual(gate.inspect(sequence=7, event_ns=100, now_ns=101), TickDecision.ACCEPT)
        for invalid in (float("nan"), 1.0, "103", False, -1, 100):
            self.assertEqual(gate.freshness(now_ns=invalid), TickDecision.INVALID)
        self.assertEqual((gate.last_sequence, gate.last_event_ns, gate.last_now_ns), (7, 100, 101))
        self.assertEqual(gate.inspect(sequence=8, event_ns=104, now_ns=105), TickDecision.ACCEPT)


    def test_clock_rollback_after_stale_observation_fails_closed(self):
        gate = TickOrderGate(max_age_ns=10)
        self.assertEqual(gate.inspect(sequence=1, event_ns=100, now_ns=101), TickDecision.ACCEPT)
        self.assertEqual(gate.freshness(now_ns=120), TickDecision.STALE)
        self.assertEqual(gate.freshness(now_ns=105), TickDecision.INVALID)
        self.assertEqual(gate.inspect(sequence=2, event_ns=105, now_ns=105), TickDecision.INVALID)
        self.assertEqual((gate.last_sequence, gate.last_event_ns), (1, 100))
        self.assertEqual(gate.inspect(sequence=2, event_ns=121, now_ns=121), TickDecision.ACCEPT)

if __name__ == "__main__":
    unittest.main()
