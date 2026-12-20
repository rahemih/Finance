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


    def test_conflicting_same_timestamp_cannot_poison_other_venue(self):
        gate = TickFreshnessGate(max_age_ms=100)
        broker = observation("broker", "EURUSD", 1000)
        crypto = observation("paper", "BTCUSDT", 1000)
        self.assertEqual(gate.accept(parse_quote(broker), 1000), "accepted")
        self.assertEqual(gate.accept(parse_quote(crypto), 1000), "accepted")
        baseline = dict(gate.last_seen)

        # A conflicting price at the same timestamp must not replace the
        # broker watermark or disrupt the independent paper-market stream.
        conflict = observation("broker", "EURUSD", 1000, bid="1.015", ask="1.025")
        self.assertEqual(gate.accept(parse_quote(conflict), 1000), "timestamp_conflict")
        self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(
            gate.accept(parse_quote(observation("paper", "BTCUSDT", 1001)), 1001),
            "accepted",
        )
        self.assertEqual(gate.last_seen[("broker", "EURUSD")], baseline[("broker", "EURUSD")])
        self.assertEqual(gate.accept(parse_quote(broker), 1001), "duplicate")


    def test_invalid_policy_never_advances_either_stream(self):
        gate = TickFreshnessGate(max_age_ms=100)
        broker = parse_quote(observation("broker", "EURUSD", 1000))
        crypto = parse_quote(observation("paper", "BTCUSDT", 1000))
        self.assertEqual(gate.accept(broker, 1000), "accepted")
        baseline = dict(gate.last_seen)

        # A misconfigured freshness policy must fail closed even for otherwise
        # valid, independent observations and must not mutate prior evidence.
        for invalid in (True, -1, "100", 2**63):
            with self.subTest(invalid=invalid):
                gate.max_age_ms = invalid
                self.assertEqual(gate.accept(crypto, 1000), "invalid_policy")
                self.assertEqual(gate.last_seen, baseline)

        gate.max_age_ms = 100
        self.assertEqual(gate.accept(crypto, 1000), "accepted")
        self.assertEqual(gate.last_seen[("broker", "EURUSD")], baseline[("broker", "EURUSD")])


if __name__ == "__main__":
    unittest.main()
