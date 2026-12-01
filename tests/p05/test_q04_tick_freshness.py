"""Offline synthetic Q04 ordering and freshness acceptance tests."""
import unittest
from scripts.q03_feed_schema import parse_quote
from scripts.q04_tick_freshness import TickFreshnessGate

BASE = dict(venue="synthetic", symbol="EURUSD", bid="1.01", ask="1.02", timestamp_ms=1000)
def q(**changes):
    return parse_quote({**BASE, **changes})

class TickGateTests(unittest.TestCase):
    def test_order_and_clock(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(), 1000), "accepted")
        self.assertEqual(gate.accept(q(), 1000), "duplicate")
        self.assertEqual(gate.accept(q(bid="1.00"), 1000), "timestamp_conflict")
        self.assertEqual(gate.accept(q(timestamp_ms=999), 1000), "out_of_order")
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1000), "future_tick")
        self.assertEqual(gate.accept(q(timestamp_ms=1002), 1203), "stale_tick")
        self.assertEqual(gate.accept(q(timestamp_ms=1002), 1002), "accepted")

    def test_invalid_inputs_and_isolation(self):
        gate = TickFreshnessGate(10)
        self.assertEqual(gate.accept(q(bid="-1"), 1000), "quarantined")
        self.assertEqual(gate.accept(q(), True), "invalid_clock")
        self.assertEqual(gate.accept(q(), 1000), "accepted")
        self.assertEqual(gate.accept(q(symbol="BTCUSDT"), 1000), "accepted")
        self.assertEqual(TickFreshnessGate(-1).accept(q(), 1000), "invalid_policy")

if __name__ == "__main__":
    unittest.main()
