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
    if utc_epoch_s < 0 or broker_wall_epoch_s < 0:
        return OffsetDecision.INVALID
    if not -14 * 60 <= declared_offset_minutes <= 14 * 60:
        return OffsetDecision.INVALID
    expected_delta = declared_offset_minutes * 60
    return (OffsetDecision.MATCH if broker_wall_epoch_s - utc_epoch_s == expected_delta
            else OffsetDecision.MISMATCH)


def validate_offset_transition(
    *, previous_declared_offset_minutes: int,
    current_declared_offset_minutes: int,
    offset_change_authorized: bool,
) -> OffsetDecision:
    """Require explicit authorization for broker UTC-offset changes (e.g. DST).

    This is a synthetic policy check, not a broker entitlement or timestamp
    conversion. The caller must independently validate each wall-clock sample.
    """
    if (type(previous_declared_offset_minutes) is not int
            or type(current_declared_offset_minutes) is not int
            or type(offset_change_authorized) is not bool):
        return OffsetDecision.INVALID
    if not all(-840 <= value <= 840 for value in
               (previous_declared_offset_minutes, current_declared_offset_minutes)):
        return OffsetDecision.INVALID
    if (previous_declared_offset_minutes != current_declared_offset_minutes
            and not offset_change_authorized):
        return OffsetDecision.MISMATCH
    return OffsetDecision.MATCH


def validate_broker_clock_sample(
    *, utc_epoch_s: int, broker_wall_epoch_s: int,
    previous_declared_offset_minutes: int, current_declared_offset_minutes: int,
    offset_change_authorized: bool,
) -> OffsetDecision:
    """Require both transition authorization and exact wall-clock agreement.

    Never convert timestamps or treat a matching observation as permission to
    accept an unapproved offset change. Offline, read-only policy primitive.
    """
    # Invalid wall-clock samples take precedence over a policy mismatch.
    # Never classify malformed evidence as merely an unauthorized transition.
    observation = validate_broker_offset(
        utc_epoch_s=utc_epoch_s,
        broker_wall_epoch_s=broker_wall_epoch_s,
        declared_offset_minutes=current_declared_offset_minutes,
    )
    transition = validate_offset_transition(
        previous_declared_offset_minutes=previous_declared_offset_minutes,
        current_declared_offset_minutes=current_declared_offset_minutes,
        offset_change_authorized=offset_change_authorized,
    )
    # Malformed transition evidence must never be hidden by a wall-time mismatch.
    if transition is OffsetDecision.INVALID:
        return transition
    if observation is OffsetDecision.INVALID:
        return observation
    if transition is not OffsetDecision.MATCH:
        return transition
    return observation
