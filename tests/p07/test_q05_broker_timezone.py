"""Synthetic Q05 tests: offsets are explicit, not guessed from host timezone."""
import unittest
from scripts.q05_broker_timezone import BrokerTimeEvidence, validate_broker_time

class BrokerTimezoneTests(unittest.TestCase):
    def test_explicit_offset_preserves_raw_time(self):
        evidence = validate_broker_time(3_600_001, "+01:00")
        self.assertEqual(evidence, BrokerTimeEvidence(3_600_001, 60, 1))
        self.assertEqual(validate_broker_time(1, "Z"), BrokerTimeEvidence(1, 0, 1))
        self.assertEqual(validate_broker_time(1, "-01:00"), BrokerTimeEvidence(1, -60, 3_600_001))

    def test_ambiguous_offsets_fail_closed(self):
        for offset in (None, "", "UTC", "+1:00", "+15:00", "-14:30", "+00:60", " +01:00", 60):
            with self.subTest(offset=offset):
                self.assertIsInstance(validate_broker_time(1_000_000, offset), str)

    def test_negative_zero_means_unknown_offset_not_utc(self):
        self.assertEqual(validate_broker_time(1_000_000, "-00:00"), "unknown_offset")
        self.assertEqual(validate_broker_time(1_000_000, "+00:00"), BrokerTimeEvidence(1_000_000, 0, 1_000_000))
        self.assertEqual(validate_broker_time(1_000_000, "Z"), BrokerTimeEvidence(1_000_000, 0, 1_000_000))

    def test_invalid_timestamps_and_underflow(self):
        for value in (0, -1, True, 1.5, 2**63):
            self.assertEqual(validate_broker_time(value, "Z"), "invalid_timestamp")
        self.assertEqual(validate_broker_time(1, "+01:00"), "utc_timestamp_out_of_range")
