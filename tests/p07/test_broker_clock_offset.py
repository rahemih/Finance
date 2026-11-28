"""Offline Q05 checks: preserve timestamps and reject ambiguous offset claims."""
import unittest

from adapters.market_data.broker_clock_offset import (
    OffsetDecision,
    validate_broker_offset,
)


class BrokerClockOffsetTests(unittest.TestCase):
    def test_positive_negative_and_half_hour_offsets(self):
        for minutes in (0, 210, 330, -300, -840, 840):
            with self.subTest(minutes=minutes):
                self.assertEqual(
                    validate_broker_offset(
                        utc_epoch_s=1_800_000_000,
                        broker_wall_epoch_s=1_800_000_000 + minutes * 60,
                        declared_offset_minutes=minutes,
                    ),
                    OffsetDecision.MATCH,
                )

    def test_mismatch_never_corrected(self):
        observed = 1_800_000_000 + 3 * 3600
        self.assertEqual(
            validate_broker_offset(
                utc_epoch_s=1_800_000_000,
                broker_wall_epoch_s=observed,
                declared_offset_minutes=120,
            ),
            OffsetDecision.MISMATCH,
        )
        self.assertEqual(observed, 1_800_010_800)

    def test_day_rollover_and_dst_shift_require_exact_declared_offset(self):
        utc = 1_800_000_000
        self.assertEqual(
            validate_broker_offset(utc_epoch_s=utc,
                                   broker_wall_epoch_s=utc + 14 * 3600,
                                   declared_offset_minutes=840),
            OffsetDecision.MATCH,
        )
        # An unannounced broker DST shift must not be silently normalized.
        self.assertEqual(
            validate_broker_offset(utc_epoch_s=utc,
                                   broker_wall_epoch_s=utc + 3 * 3600,
                                   declared_offset_minutes=120),
            OffsetDecision.MISMATCH,
        )

    def test_invalid_values_fail_closed(self):
        for utc, wall, offset in (
            (True, 100, 0), (100, 100.0, 0), (100, 100, False),
            (100, 100, 841), (100, 100, -841), (100, 100, "0"),
        ):
            with self.subTest(values=(utc, wall, offset)):
                self.assertEqual(
                    validate_broker_offset(
                        utc_epoch_s=utc,
                        broker_wall_epoch_s=wall,
                        declared_offset_minutes=offset,
                    ),
                    OffsetDecision.INVALID,
                )

    def test_subminute_drift_and_offset_boundary_are_not_rounded(self):
        utc = 1_800_000_000
        for drift_seconds in (-1, 1, -59, 59):
            with self.subTest(drift_seconds=drift_seconds):
                self.assertEqual(
                    validate_broker_offset(
                        utc_epoch_s=utc,
                        broker_wall_epoch_s=utc + 330 * 60 + drift_seconds,
                        declared_offset_minutes=330,
                    ),
                    OffsetDecision.MISMATCH,
                )
        self.assertEqual(
            validate_broker_offset(
                utc_epoch_s=utc,
                broker_wall_epoch_s=utc - 840 * 60,
                declared_offset_minutes=-840,
            ),
            OffsetDecision.MATCH,
        )


if __name__ == "__main__":
    unittest.main()
