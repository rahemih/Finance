"""Synthetic P07 broker clock-offset evidence; never adjusts source timestamps.

broker_wall_epoch_s is the broker's wall-clock components encoded as if UTC,
NOT an actual UTC instant. Caller must retain the original broker timestamp.
"""
from enum import Enum


class OffsetDecision(str, Enum):
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    INVALID = "INVALID"


def validate_broker_offset(
    *, utc_epoch_s: int, broker_wall_epoch_s: int, declared_offset_minutes: int
) -> OffsetDecision:
    """Compare a declared UTC offset against observed broker wall time, fail closed."""
    values = (utc_epoch_s, broker_wall_epoch_s, declared_offset_minutes)
    if any(type(value) is not int for value in values):
        return OffsetDecision.INVALID
    if not -14 * 60 <= declared_offset_minutes <= 14 * 60:
        return OffsetDecision.INVALID
    expected_delta = declared_offset_minutes * 60
    return (OffsetDecision.MATCH if broker_wall_epoch_s - utc_epoch_s == expected_delta
            else OffsetDecision.MISMATCH)
