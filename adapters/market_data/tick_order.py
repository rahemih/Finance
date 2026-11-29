"""Pure, per-instrument synthetic tick-order gate; no network or order execution."""
from dataclasses import dataclass
from enum import Enum


class TickDecision(str, Enum):
    ACCEPT = "ACCEPT"
    STALE = "STALE"
    DUPLICATE = "DUPLICATE"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    INVALID = "INVALID"


@dataclass
class TickOrderGate:
    max_age_ns: int
    last_sequence: int | None = None
    last_event_ns: int | None = None
    last_now_ns: int | None = None
    last_checked_now_ns: int | None = None

    def __post_init__(self) -> None:
        if type(self.max_age_ns) is not int or self.max_age_ns < 0:
            raise ValueError("max_age_ns must be a nonnegative integer")

    def freshness(self, *, now_ns: int) -> TickDecision:
        """Recheck the last accepted tick without changing its watermark."""
        if type(now_ns) is not int or now_ns < 0:
            return TickDecision.INVALID
        if self.last_event_ns is None or self.last_now_ns is None:
            return TickDecision.INVALID
        if now_ns < max(self.last_now_ns, self.last_checked_now_ns if self.last_checked_now_ns is not None else self.last_now_ns):
            return TickDecision.INVALID
        self.last_checked_now_ns = now_ns
        if now_ns < self.last_event_ns or now_ns - self.last_event_ns > self.max_age_ns:
            return TickDecision.STALE
        return TickDecision.ACCEPT

    def inspect(self, *, sequence: int, event_ns: int, now_ns: int) -> TickDecision:
        if any(type(v) is not int or v < 0 for v in (sequence, event_ns, now_ns)):
            return TickDecision.INVALID
        if self.last_checked_now_ns is not None and now_ns < self.last_checked_now_ns:
            return TickDecision.INVALID
        if self.last_now_ns is not None and now_ns < self.last_now_ns:
            return TickDecision.INVALID
        # Every well-formed, non-regressing observation advances the clock guard,
        # including duplicate and out-of-order ticks. Never advance quote watermarks
        # for rejected events.
        self.last_checked_now_ns = now_ns
        if event_ns > now_ns or now_ns - event_ns > self.max_age_ns:
            # Remember the observed clock even when the quote is stale; otherwise
            # a later clock rollback could make old data appear fresh again.
            self.last_checked_now_ns = now_ns
            return TickDecision.STALE
        if self.last_sequence is not None:
            if sequence == self.last_sequence:
                return (TickDecision.DUPLICATE if event_ns == self.last_event_ns
                        else TickDecision.OUT_OF_ORDER)
            if sequence < self.last_sequence:
                return TickDecision.OUT_OF_ORDER
            # Equal timestamps with a higher sequence are replayed data, not a new tick.
            if self.last_event_ns is not None and event_ns <= self.last_event_ns:
                return TickDecision.OUT_OF_ORDER
        self.last_sequence, self.last_event_ns, self.last_now_ns = sequence, event_ns, now_ns
        self.last_checked_now_ns = now_ns
        return TickDecision.ACCEPT
