"""Q03→Q04 offline integration: invalid feeds cannot poison independent streams."""
import unittest

from scripts.q03_feed_schema import Quarantined, parse_quote
from scripts.q04_tick_freshness import TickFreshnessGate


def observation(venue, symbol, timestamp_ms, bid="1.01", ask="1.02"):
    return {"venue": venue, "symbol": symbol, "timestamp_ms": timestamp_ms,
            "bid": bid, "ask": ask}


class FeedToFreshnessIntegrationTests(unittest.TestCase):
    def test_quarantine_recovery_and_independent_watermarks(self):
        gate = TickFreshnessGate(max_age_ms=100)
        a = observation("broker", "EURUSD", 1000)
        b = observation("paper", "BTCUSDT", 1000)
        self.assertEqual(gate.accept(parse_quote(a), 1000), "accepted")
        self.assertEqual(gate.accept(parse_quote(b), 1000), "accepted")
        baseline = dict(gate.last_seen)

        for malformed in (
            observation("broker", "EURUSD", 1001, bid="-1"),
            observation("broker", "EURUSD", 1001, bid="2.00", ask="1.00"),
            observation("broker", "EURUSD", True),
            observation("broker", "EURUSD", 1001, bid="NaN"),
        ):
            with self.subTest(malformed=malformed):
                parsed = parse_quote(malformed)
                self.assertIsInstance(parsed, Quarantined)
                self.assertEqual(gate.accept(parsed, 1001), "quarantined")
                self.assertEqual(gate.last_seen, baseline)

        self.assertEqual(
            gate.accept(parse_quote(observation("broker", "EURUSD", 1001)), 1001),
            "accepted",
        )
        self.assertEqual(
            gate.accept(parse_quote(observation("paper", "BTCUSDT", 1000)), 1001),
            "duplicate",
        )
        self.assertEqual(gate.last_seen[("broker", "EURUSD")][0], 1001)
        self.assertEqual(gate.last_seen[("paper", "BTCUSDT")][0], 1000)

    def test_invalid_freshness_inputs_do_not_advance_watermark(self):
        gate = TickFreshnessGate(max_age_ms=100)
        self.assertEqual(gate.accept(parse_quote(observation("broker", "EURUSD", 1000)), 1000), "accepted")
        baseline = dict(gate.last_seen)
        cases = (
            (observation("broker", "EURUSD", 1001), True, "invalid_clock"),
            (observation("broker", "EURUSD", 1001), 1000, "future_tick"),
            (observation("broker", "EURUSD", 999), 1000, "out_of_order"),
            (observation("broker", "EURUSD", 1001), 1202, "stale_tick"),
        )
        for raw, now, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(gate.accept(parse_quote(raw), now), reason)
                self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(gate.accept(parse_quote(observation("broker", "EURUSD", 1001)), 1001), "accepted")


if __name__ == "__main__":
    unittest.main()
