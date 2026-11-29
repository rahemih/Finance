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
        # Keep sequence/event/clock watermarks across reconnects. Clearing them
        # would allow a replayed pre-disconnect tick to authorize this session.

    def observe(self, *, sequence: int, event_ns: int, now_ns: int) -> TickDecision:
        if self.state == FeedState.DISCONNECTED:
            return TickDecision.INVALID
        result = self.ticks.inspect(sequence=sequence, event_ns=event_ns, now_ns=now_ns)
        if result == TickDecision.ACCEPT:
            self.state = FeedState.FRESH
        else:
            # Replays, duplicates and invalid observations revoke freshness too.
            self.state = FeedState.STALE
        return result

    def freshness(self, *, now_ns: int) -> TickDecision:
        if self.state in (FeedState.DISCONNECTED, FeedState.AWAITING_FRESH_TICK):
            return TickDecision.INVALID
        result = self.ticks.freshness(now_ns=now_ns)
        if result != TickDecision.ACCEPT:
            self.state = FeedState.STALE
        return result
