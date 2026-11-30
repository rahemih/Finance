import unittest

from adapters.market_data.reconnect_state import FeedState, ReadOnlyReconnectGate
from adapters.market_data.tick_order import TickDecision, TickOrderGate


class ReconnectTests(unittest.TestCase):
    def setUp(self):
        self.gate = ReadOnlyReconnectGate(TickOrderGate(max_age_ns=10))

    def test_disconnected_rejects_ticks(self):
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.INVALID)
        self.assertEqual(self.gate.state, FeedState.DISCONNECTED)

    def test_reconnect_requires_new_tick(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.freshness(now_ns=100), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        self.assertEqual(self.gate.state, FeedState.AWAITING_FRESH_TICK)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=101, now_ns=101), TickDecision.ACCEPT)

    def test_stale_after_reconnect_fails_closed(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=90, now_ns=101), TickDecision.STALE)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.freshness(now_ns=102), TickDecision.INVALID)

    def test_replayed_tick_after_reconnect_cannot_authorize(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=101), TickDecision.DUPLICATE)
        self.assertNotEqual(self.gate.state, FeedState.FRESH)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=101, now_ns=101), TickDecision.ACCEPT)

    def test_duplicate_revokes_previously_fresh_state(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=101), TickDecision.DUPLICATE)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.INVALID)

    def test_disconnect_revokes_freshness_until_new_valid_tick(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.assertEqual(self.gate.freshness(now_ns=102), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=102, now_ns=102), TickDecision.INVALID)
        self.gate.reconnect()
        self.assertEqual(self.gate.freshness(now_ns=103), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=103, now_ns=103), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=103), TickDecision.ACCEPT)

    def test_repeated_reconnect_does_not_clear_replay_watermark(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=7, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        self.gate.reconnect()
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=7, event_ns=100, now_ns=101), TickDecision.DUPLICATE)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.observe(sequence=8, event_ns=102, now_ns=102), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=102), TickDecision.ACCEPT)

    def test_new_sequence_with_replayed_timestamp_stays_blocked(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=10, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        # Increasing the sequence alone does not establish a fresh quote.
        self.assertEqual(self.gate.observe(sequence=11, event_ns=100, now_ns=101), TickDecision.OUT_OF_ORDER)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=11, event_ns=102, now_ns=102), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=102), TickDecision.ACCEPT)

    def test_future_dated_quote_cannot_restore_freshness(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=2, event_ns=110, now_ns=105), TickDecision.STALE)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.freshness(now_ns=105), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=106, now_ns=106), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=106), TickDecision.ACCEPT)

    def test_clock_rollback_across_reconnect(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=2, event_ns=99, now_ns=99), TickDecision.INVALID)
        self.assertNotEqual(self.gate.state, FeedState.FRESH)


    def test_timeout_requires_newer_tick_and_rejects_clock_rollback(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=111), TickDecision.STALE)
        self.assertEqual(self.gate.state, FeedState.STALE)
        self.assertEqual(self.gate.freshness(now_ns=105), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=106, now_ns=106), TickDecision.INVALID)
        self.assertEqual(self.gate.observe(sequence=2, event_ns=112, now_ns=112), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=112), TickDecision.ACCEPT)

    def test_disconnected_observation_does_not_advance_tick_watermarks(self):
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=1, event_ns=100, now_ns=100), TickDecision.ACCEPT)
        self.gate.disconnect()
        # A transport callback arriving after disconnect must not mutate the
        # accepted quote or observed clock; no external I/O is involved.
        self.assertEqual(self.gate.observe(sequence=99, event_ns=1000, now_ns=1000), TickDecision.INVALID)
        self.assertEqual(self.gate.ticks.last_sequence, 1)
        self.assertEqual(self.gate.ticks.last_checked_now_ns, 100)
        self.gate.reconnect()
        self.assertEqual(self.gate.observe(sequence=2, event_ns=101, now_ns=101), TickDecision.ACCEPT)
        self.assertEqual(self.gate.freshness(now_ns=101), TickDecision.ACCEPT)

if __name__ == "__main__":
    unittest.main()
