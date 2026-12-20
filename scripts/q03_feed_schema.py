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
    # Force the Mapping length contract before consuming untrusted keys.
    # set(raw) alone may never invoke a hostile __len__ implementation.
    if len(raw) != 5:
        return Quarantined("invalid_fields")
    if set(raw) != {"venue", "symbol", "bid", "ask", "timestamp_ms"}:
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



def parse_toobit_public_book_ticker(raw: object) -> Quote | Quarantined:
    """Parse one Toobit public SPOT bookTicker response for BTCUSDT only.

    The documented REST endpoint returns an array. Accept exactly one row
    (the caller must request BTCUSDT); reject empty or multi-row responses
    rather than guessing which market observation to display. A single
    mapping remains accepted for callers that already selected one row.

    This is unauthenticated market-data evidence only. It cannot establish
    account mode, demo routing, order capability or an owner order receipt.
    """
    try:
        if type(raw) is list:
            if len(raw) != 1:
                return Quarantined("invalid_response_cardinality")
            raw = raw[0]
        if not isinstance(raw, Mapping):
            return Quarantined("invalid_shape")
        if len(raw) != 6 or set(raw) != {"t", "s", "b", "bq", "a", "aq"}:
            return Quarantined("invalid_fields")
        if type(raw["s"]) is not str or raw["s"] != "BTCUSDT":
            return Quarantined("invalid_identity")
        # A book side with no positive displayed quantity is not a usable
        # two-sided public quote for this read-only display contract.
        for key in ("bq", "aq"):
            value = raw[key]
            if type(value) is not str or not re.fullmatch(
                    r"[0-9]{1,18}(?:\.[0-9]{1,18})?", value):
                return Quarantined("invalid_quantity")
            quantity = Decimal(value)
            if not quantity.is_finite() or quantity <= 0:
                return Quarantined("invalid_quantity")
        return parse_quote({
            "venue": "toobit_public",
            "symbol": raw["s"],
            "bid": raw["b"],
            "ask": raw["a"],
            "timestamp_ms": raw["t"],
        })
    except Exception:
        # Treat malformed or hostile response mappings as quarantined data.
        return Quarantined("invalid_fields")
