"""D02 deterministic paper-only order lifecycle. No network, venue SDK or order submission."""
from dataclasses import dataclass, field
from enum import Enum


class Status(str, Enum):
    PENDING = "PENDING"
    UNKNOWN_ACK = "UNKNOWN_ACK"
    ACKED = "ACKED"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"


@dataclass
class PaperOrder:
    venue: str
    side: str
    client_id: str
    quantity: int
    status: Status = Status.PENDING
    filled: int = 0
    seen_events: dict[str, tuple[str, int]] = field(default_factory=dict)

    def __post_init__(self):
        # Reject forged initial lifecycle state: only apply() may advance an order.
        if (self.status is not Status.PENDING or type(self.filled) is not int
                or self.filled != 0 or type(self.seen_events) is not dict
                or self.seen_events):
            raise ValueError("paper order must start pending and unfilled")
        if type(self.venue) is not str or self.venue not in ("xchief_mt5_paper", "toobit_local_paper"):
            raise ValueError("offline paper venue required")
        if type(self.side) is not str or self.side not in ("BUY", "SELL") or type(self.quantity) is not int or self.quantity <= 0:
            raise ValueError("invalid paper order")
        if (type(self.client_id) is not str or not self.client_id.strip()
                or self.client_id != self.client_id.strip()
                or not self.client_id.isascii()
                or any(not char.isprintable() for char in self.client_id)):
            raise ValueError("client_id required")

    def apply(self, event_id: str, action: str, *, fill: int = 0) -> Status:
        """Replay is idempotent; ambiguous ACK never authorizes a second submission."""
        if (type(event_id) is not str or not event_id.strip()
                or event_id != event_id.strip()
                or not event_id.isascii()
                or any(not char.isprintable() for char in event_id)):
            raise ValueError("event_id required")
        if type(action) is not str:
            raise ValueError("action must be a plain string")
        # Validate fill types before replay lookup: bool compares equal to int in Python.
        # A forged replay with fill=True must not match a recorded fill=1.
        if action == "FILL" and type(fill) is not int:
            raise ValueError("invalid synthetic fill")
        if action != "FILL" and (type(fill) is not int or fill != 0):
            raise ValueError("non-fill event cannot carry quantity")
        if event_id in self.seen_events:
            # Exact action type matters: a string-like spoof must not reuse an event.
            if type(action) is not str or self.seen_events[event_id] != (action, fill):
                raise ValueError("event_id payload collision")
            return self.status
        if action == "ACK_UNKNOWN" and self.status == Status.PENDING:
            self.status = Status.UNKNOWN_ACK
        elif action == "ACK" and self.status in (Status.PENDING, Status.UNKNOWN_ACK, Status.PARTIAL):
            # Delayed ACK must preserve cumulative partial fill evidence.
            if self.status is not Status.PARTIAL:
                self.status = Status.ACKED
        elif action == "FILL" and self.status in (Status.ACKED, Status.PARTIAL):
            if type(fill) is not int or not 0 < fill <= self.quantity - self.filled:
                raise ValueError("invalid synthetic fill")
            self.filled += fill
            self.status = Status.FILLED if self.filled == self.quantity else Status.PARTIAL
        elif action == "CANCEL" and self.status in (Status.ACKED, Status.PARTIAL):
            self.status = Status.CANCELLED
        else:
            raise ValueError("unsafe or inconsistent lifecycle transition")
        self.seen_events[event_id] = (action, fill)
        return self.status

    def reconcile(self, *, reported_filled: int, reported_status: Status) -> bool:
        """No mutation on discrepancy; fail closed for unknown external state."""
        return (self.status not in (Status.PENDING, Status.UNKNOWN_ACK)
                and type(reported_filled) is int and reported_filled == self.filled
                and reported_status is self.status)


class PaperBook:
    def __init__(self):
        self.orders = {}

    def retry_lookup(self, venue: str, side: str, client_id: str, quantity: int) -> PaperOrder:
        """Resolve an ambiguous ACK locally; never create or resubmit an order."""
        candidate = PaperOrder(venue, side, client_id, quantity)
        existing = self.orders.get(candidate.client_id)
        if existing is None:
            raise ValueError("unknown client_id; external retry forbidden")
        if (existing.venue, existing.side, existing.quantity) != (venue, side, quantity):
            raise ValueError("client_id collision")
        if existing.status is not Status.UNKNOWN_ACK:
            raise ValueError("retry lookup requires unresolved ACK")
        return existing

    def create(self, venue: str, side: str, client_id: str, quantity: int) -> PaperOrder:
        # Validate even on replay: Python considers True == 1, so a bool quantity
        # must never silently pass the idempotency lookup for an existing order.
        candidate = PaperOrder(venue, side, client_id, quantity)
        if client_id in self.orders:
            existing = self.orders[client_id]
            if (existing.venue, existing.side, existing.quantity) != (venue, side, quantity):
                raise ValueError("client_id collision")
            return existing
        self.orders[client_id] = candidate
        return candidate
