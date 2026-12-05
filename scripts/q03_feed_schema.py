"""Q03: deterministic, offline quote validation and quarantine; no network or orders."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Mapping


@dataclass(frozen=True)
class Quote:
    venue: str
    symbol: str
    bid: Decimal
    ask: Decimal
    timestamp_ms: int


@dataclass(frozen=True)
class Quarantined:
    reason: str


def parse_quote(raw: object) -> Quote | Quarantined:
    """Fail closed for malformed Mapping implementations, never emit a quote."""
    try:
        return _parse_quote_mapping(raw)
    except Exception:
        # External Mapping implementations can raise during iteration or lookup.
        # Treat these as untrusted observations, not a feed-processing crash.
        return Quarantined("invalid_fields")


def _parse_quote_mapping(raw: object) -> Quote | Quarantined:
    """Reject malformed observations without coercing timestamps or prices."""
    if not isinstance(raw, Mapping):
        return Quarantined("invalid_shape")
    # Force the Mapping length contract before consuming untrusted keys.\n    # set(raw) alone may never invoke a hostile __len__ implementation.\n    if len(raw) != 5:\n        return Quarantined("invalid_fields")\n    if set(raw) != {"venue", "symbol", "bid", "ask", "timestamp_ms"}:
        return Quarantined("invalid_fields")
    venue, symbol = raw["venue"], raw["symbol"]
    if not all(type(v) is str and 1 <= len(v) <= 64 and v == v.strip() and v.isascii() and v[0].isalnum() and all(ch.isalnum() or ch in "._:-" for ch in v) for v in (venue, symbol)):
        return Quarantined("invalid_identity")
    timestamp = raw["timestamp_ms"]
    if type(timestamp) is not int or timestamp <= 0 or timestamp > 2**63 - 1:
        return Quarantined("invalid_timestamp")
    prices = []
    for key in ("bid", "ask"):
        value = raw[key]
        if type(value) is not str or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,18})?", value):
            return Quarantined("invalid_price")
        try:
            price = Decimal(value)
        except InvalidOperation:
            return Quarantined("invalid_price")
        if not price.is_finite() or price <= 0:
            return Quarantined("invalid_price")
        prices.append(price)
    if prices[0] > prices[1]:
        return Quarantined("crossed_market")
    return Quote(venue, symbol, prices[0], prices[1], timestamp)
