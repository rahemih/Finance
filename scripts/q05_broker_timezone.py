"""Q05: offline broker timestamp offset validation; never silently normalize."""
from dataclasses import dataclass
import re

_OFFSET = re.compile(r"([+-])(0[0-9]|1[0-4]):([0-5][0-9])\Z")

@dataclass(frozen=True)
class BrokerTimeEvidence:
    timestamp_ms: int
    offset_minutes: int
    utc_timestamp_ms: int


def validate_broker_time(timestamp_ms: object, offset: object) -> BrokerTimeEvidence | str:
    """Explicit offset is mandatory; caller receives original and UTC time."""
    if type(timestamp_ms) is not int or not 0 < timestamp_ms <= 2**63 - 1:
        return "invalid_timestamp"
    if type(offset) is not str:
        return "missing_or_invalid_offset"
    if offset == "Z":
        minutes = 0
    else:
        match = _OFFSET.fullmatch(offset)
        if match is None:
            return "missing_or_invalid_offset"
        # RFC 3339 -00:00 means the local offset is unknown, not UTC.
        # Do not silently interpret an unknown broker timezone as zero.
        if offset == "-00:00":
            return "unknown_offset"
        hours, mins = int(match[2]), int(match[3])
        if hours == 14 and mins != 0:
            return "invalid_offset_range"
        minutes = (1 if match[1] == "+" else -1) * (hours * 60 + mins)
    utc_ms = timestamp_ms - minutes * 60_000
    if not 0 < utc_ms <= 2**63 - 1:
        return "utc_timestamp_out_of_range"
    return BrokerTimeEvidence(timestamp_ms, minutes, utc_ms)
