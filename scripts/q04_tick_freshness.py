"""Synthetic-only, fail-closed tick ordering gate (Q04)."""
from dataclasses import dataclass, field
from scripts.q03_feed_schema import Quote, Quarantined


@dataclass
class TickFreshnessGate:
    max_age_ms: int
    last_seen: dict[tuple[str, str], tuple[int, str, str]] = field(default_factory=dict)

    def accept(self, quote: Quote | Quarantined, now_ms: int) -> str:
        if type(self.max_age_ms) is not int or self.max_age_ms < 0:
            return "invalid_policy"
        if type(now_ms) is not int or now_ms <= 0 or now_ms > 2**63 - 1:
            return "invalid_clock"
        if not isinstance(quote, Quote):
            return "quarantined"
        if quote.timestamp_ms > now_ms:
            return "future_tick"
        if now_ms - quote.timestamp_ms > self.max_age_ms:
            return "stale_tick"
        key = (quote.venue, quote.symbol)
        previous = self.last_seen.get(key)
        if previous is not None:
            if quote.timestamp_ms < previous[0]:
                return "out_of_order"
            if quote.timestamp_ms == previous[0]:
                return "duplicate" if (str(quote.bid), str(quote.ask)) == previous[1:] else "timestamp_conflict"
        self.last_seen[key] = (quote.timestamp_ms, str(quote.bid), str(quote.ask))
        return "accepted"
