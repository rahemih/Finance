"""Offline synthetic Q04 ordering and freshness acceptance tests."""
import unittest
from decimal import Decimal
from scripts.q03_feed_schema import Quote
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

    def test_out_of_range_policy_fails_closed(self):
        for invalid_age in (2**63, 2**80, True, 1.5):
            with self.subTest(max_age_ms=invalid_age):
                gate = TickFreshnessGate(invalid_age)
                self.assertEqual(gate.accept(q(), 1000), "invalid_policy")
                self.assertEqual(gate.last_seen, {})
        self.assertEqual(TickFreshnessGate(2**63 - 1).accept(q(), 1000), "accepted")

    def test_equivalent_decimal_scale_is_duplicate_not_conflict(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(bid="1.01", ask="1.02"), 1000), "accepted")
        snapshot = dict(gate.last_seen)
        self.assertEqual(gate.accept(q(bid="1.010", ask="1.020"), 1000), "duplicate")
        self.assertEqual(gate.last_seen, snapshot)
        self.assertEqual(gate.accept(q(bid="1.011", ask="1.020"), 1000), "timestamp_conflict")
        self.assertEqual(gate.last_seen, snapshot)

    def test_rejected_ticks_never_advance_watermark(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(timestamp_ms=1000), 1000), "accepted")
        baseline = dict(gate.last_seen)
        rejected = (
            (q(timestamp_ms=999), 1000, "out_of_order"),
            (q(timestamp_ms=1000, bid="1.00"), 1000, "timestamp_conflict"),
            (q(timestamp_ms=1001), 1000, "future_tick"),
            (q(timestamp_ms=1001), 1102, "stale_tick"),
            (q(bid="-1"), 1000, "quarantined"),
        )
        for quote, clock, reason in rejected:
            with self.subTest(reason=reason):
                self.assertEqual(gate.accept(quote, clock), reason)
                self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "accepted")

    def test_venue_symbol_watermarks_are_independent(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(venue="alpha"), 1000), "accepted")
        self.assertEqual(gate.accept(q(venue="beta"), 1000), "accepted")
        self.assertEqual(gate.accept(q(symbol="GBPUSD"), 1000), "accepted")
        self.assertEqual(len(gate.last_seen), 3)
        self.assertEqual(gate.accept(q(venue="alpha"), 1000), "duplicate")
        self.assertEqual(gate.accept(q(venue="beta", timestamp_ms=1001), 1001), "accepted")
        self.assertEqual(gate.accept(q(venue="alpha", timestamp_ms=999), 1001), "out_of_order")

    def test_freshness_threshold_is_inclusive_and_rejection_preserves_state(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(timestamp_ms=1000), 1100), "accepted")
        baseline = dict(gate.last_seen)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1102), "stale_tick")
        self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1101), "accepted")

    def test_zero_age_policy_requires_exact_clock_and_preserves_watermark(self):
        gate = TickFreshnessGate(0)
        self.assertEqual(gate.accept(q(timestamp_ms=1000), 1000), "accepted")
        baseline = dict(gate.last_seen)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1000), "future_tick")
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1002), "stale_tick")
        self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "accepted")

    def test_invalid_clock_never_mutates_accepted_watermark(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(), 1000), "accepted")
        baseline = dict(gate.last_seen)
        for clock in (None, True, 0, -1, 1.5, "1000", 2**63, 2**80):
            with self.subTest(clock=clock):
                self.assertEqual(gate.accept(q(timestamp_ms=1001), clock), "invalid_clock")
                self.assertEqual(gate.last_seen, baseline)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "accepted")

    def test_runtime_policy_invalidity_preserves_watermark_and_recovers(self):
        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(), 1000), "accepted")
        baseline = dict(gate.last_seen)
        for invalid_age in (None, True, -1, 2**63, "100"):
            with self.subTest(max_age_ms=invalid_age):
                gate.max_age_ms = invalid_age
                self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "invalid_policy")
                self.assertEqual(gate.last_seen, baseline)
        gate.max_age_ms = 100
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "accepted")

    def test_quote_subclass_cannot_execute_untrusted_property(self):
        class HostileQuote(Quote):
            @property
            def timestamp_ms(self):
                raise RuntimeError("untrusted quote property accessed")

        gate = TickFreshnessGate(100)
        self.assertEqual(gate.accept(q(), 1000), "accepted")
        snapshot = dict(gate.last_seen)
        forged = object.__new__(HostileQuote)
        self.assertEqual(gate.accept(forged, 1001), "quarantined")
        self.assertEqual(gate.last_seen, snapshot)
        self.assertEqual(gate.accept(q(timestamp_ms=1001), 1001), "accepted")

    def test_direct_quote_schema_bypass_rejected(self):
        gate = TickFreshnessGate(100)
        invalid = (
            Quote(" bad", "EURUSD", Decimal("1"), Decimal("2"), 1000),
            Quote("synthetic", "EUR USD", Decimal("1"), Decimal("2"), 1000),
            Quote("synthetic", "EURUSD", Decimal("1e30"), Decimal("2e30"), 1000),
            Quote("synthetic", "EURUSD", Decimal("0.0000000000000000001"), Decimal("1"), 1000),
        )
        for quote in invalid:
            with self.subTest(quote=repr(quote)):
                self.assertEqual(gate.accept(quote, 1000), "quarantined")
                self.assertEqual(gate.last_seen, {})

    def test_direct_quote_bypass_is_quarantined_without_watermark_mutation(self):
        gate = TickFreshnessGate(100)
        baseline = q()
        self.assertEqual(gate.accept(baseline, 1000), "accepted")
        snapshot = dict(gate.last_seen)
        invalid = (
            Quote("synthetic", "EURUSD", Decimal("1"), Decimal("2"), True),
            Quote("synthetic", "EURUSD", Decimal("1"), Decimal("2"), -1),
            Quote("synthetic", "EURUSD", Decimal("NaN"), Decimal("2"), 1001),
            Quote("synthetic", "EURUSD", Decimal("2"), Decimal("1"), 1001),
            Quote("", "EURUSD", Decimal("1"), Decimal("2"), 1001),
        )
        for quote in invalid:
            with self.subTest(quote=repr(quote)):
                self.assertEqual(gate.accept(quote, 1001), "quarantined")
                self.assertEqual(gate.last_seen, snapshot)

if __name__ == "__main__":
    unittest.main()
