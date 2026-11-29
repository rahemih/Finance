"""Offline, read-only reconnect gate. No transport or order operations."""
from dataclasses import dataclass
from enum import Enum

from adapters.market_data.tick_order import TickDecision, TickOrderGate


class FeedState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    AWAITING_FRESH_TICK = "AWAITING_FRESH_TICK"
    FRESH = "FRESH"
    STALE = "STALE"


@dataclass
class ReadOnlyReconnectGate:
    ticks: TickOrderGate
    state: FeedState = FeedState.DISCONNECTED

    def disconnect(self) -> None:
        self.state = FeedState.DISCONNECTED

    def reconnect(self) -> None:
        # A previous accepted quote must never authorize a new session.
        self.state = FeedState.AWAITING_FRESH_TICK
        self.ticks.last_sequence = None
        self.ticks.last_event_ns = None
        self.ticks.last_now_ns = None
        # Preserve last_checked_now_ns: rollback detection spans reconnects.

    def observe(self, *, sequence: int, event_ns: int, now_ns: int) -> TickDecision:
        if self.state == FeedState.DISCONNECTED:
            return TickDecision.INVALID
        result = self.ticks.inspect(sequence=sequence, event_ns=event_ns, now_ns=now_ns)
        if result == TickDecision.ACCEPT:
            self.state = FeedState.FRESH
        elif result in (TickDecision.STALE, TickDecision.INVALID):
            self.state = FeedState.STALE
        return result

    def freshness(self, *, now_ns: int) -> TickDecision:
        if self.state in (FeedState.DISCONNECTED, FeedState.AWAITING_FRESH_TICK):
            return TickDecision.INVALID
        result = self.ticks.freshness(now_ns=now_ns)
        if result != TickDecision.ACCEPT:
            self.state = FeedState.STALE
        return result
