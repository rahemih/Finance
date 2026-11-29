"""Offline Q05 checks: preserve timestamps and reject ambiguous offset claims."""
import unittest

from adapters.market_data.broker_clock_offset import (
    OffsetDecision,
    validate_broker_offset,
    validate_broker_clock_sample,
    validate_offset_transition,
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

    def test_negative_epoch_evidence_is_invalid_not_a_matching_offset(self):
        for utc, wall, offset in ((-1, -1, 0), (-3600, 0, 60), (0, -3600, -60)):
            with self.subTest(utc=utc, wall=wall, offset=offset):
                self.assertEqual(validate_broker_offset(
                    utc_epoch_s=utc, broker_wall_epoch_s=wall,
                    declared_offset_minutes=offset), OffsetDecision.INVALID)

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


    def test_unapproved_dst_transition_fails_closed(self):
        self.assertEqual(
            validate_offset_transition(previous_declared_offset_minutes=120,
                                       current_declared_offset_minutes=180,
                                       offset_change_authorized=False),
            OffsetDecision.MISMATCH,
        )
        self.assertEqual(
            validate_offset_transition(previous_declared_offset_minutes=120,
                                       current_declared_offset_minutes=180,
                                       offset_change_authorized=True),
            OffsetDecision.MATCH,
        )
        self.assertEqual(
            validate_offset_transition(previous_declared_offset_minutes=120,
                                       current_declared_offset_minutes=120,
                                       offset_change_authorized=False),
            OffsetDecision.MATCH,
        )
        for previous, current, approved in ((True, 120, False), (120, 841, True),
                                            (120, 180, 1)):
            with self.subTest(previous=previous, current=current, approved=approved):
                self.assertEqual(
                    validate_offset_transition(previous_declared_offset_minutes=previous,
                                               current_declared_offset_minutes=current,
                                               offset_change_authorized=approved),
                    OffsetDecision.INVALID,
                )


    def test_malformed_observation_precedes_unapproved_transition(self):
        utc = 1_800_000_000
        self.assertEqual(validate_broker_clock_sample(
            utc_epoch_s=True, broker_wall_epoch_s=utc + 180 * 60,
            previous_declared_offset_minutes=120,
            current_declared_offset_minutes=180,
            offset_change_authorized=False), OffsetDecision.INVALID)
        self.assertEqual(validate_broker_clock_sample(
            utc_epoch_s=utc, broker_wall_epoch_s="bad",
            previous_declared_offset_minutes=120,
            current_declared_offset_minutes=180,
            offset_change_authorized=False), OffsetDecision.INVALID)
        self.assertEqual(validate_broker_clock_sample(
            utc_epoch_s=utc, broker_wall_epoch_s=utc + 180 * 60,
            previous_declared_offset_minutes=120,
            current_declared_offset_minutes=180,
            offset_change_authorized=False), OffsetDecision.MISMATCH)


    def test_combined_sample_requires_transition_and_wall_clock_agreement(self):
        utc = 1_800_000_000
        kwargs = dict(utc_epoch_s=utc, broker_wall_epoch_s=utc + 180 * 60,
                      previous_declared_offset_minutes=120,
                      current_declared_offset_minutes=180)
        # Even a perfectly matching wall time cannot authorize a DST shift.
        self.assertEqual(validate_broker_clock_sample(
            **kwargs, offset_change_authorized=False), OffsetDecision.MISMATCH)
        self.assertEqual(validate_broker_clock_sample(
            **kwargs, offset_change_authorized=True), OffsetDecision.MATCH)
        self.assertEqual(validate_broker_clock_sample(
            **{**kwargs, "broker_wall_epoch_s": utc + 180 * 60 + 1},
            offset_change_authorized=True), OffsetDecision.MISMATCH)
        self.assertEqual(validate_broker_clock_sample(
            **kwargs, offset_change_authorized=1), OffsetDecision.INVALID)
        self.assertEqual(kwargs["broker_wall_epoch_s"], utc + 180 * 60)


    def test_malformed_transition_is_invalid_even_when_wall_time_disagrees(self):
        utc = 1_800_000_000
        for previous, current, approved in ((True, 180, False),
                                            (120, 841, False),
                                            (120, 180, 1)):
            with self.subTest(previous=previous, current=current, approved=approved):
                self.assertEqual(validate_broker_clock_sample(
                    utc_epoch_s=utc, broker_wall_epoch_s=utc + 1,
                    previous_declared_offset_minutes=previous,
                    current_declared_offset_minutes=current,
                    offset_change_authorized=approved), OffsetDecision.INVALID)

    def test_unmodified_offset_needs_no_transition_approval_but_still_checks_wall_time(self):
        utc = 1_800_000_000
        base = dict(utc_epoch_s=utc, previous_declared_offset_minutes=-300,
                    current_declared_offset_minutes=-300,
                    offset_change_authorized=False)
        self.assertEqual(validate_broker_clock_sample(
            **base, broker_wall_epoch_s=utc - 300 * 60), OffsetDecision.MATCH)
        self.assertEqual(validate_broker_clock_sample(
            **base, broker_wall_epoch_s=utc - 300 * 60 + 1), OffsetDecision.MISMATCH)

    def test_combined_boundary_offsets_and_unapproved_reverse_transition(self):
        utc = 1_800_000_000
        for offset in (-840, 840):
            with self.subTest(offset=offset):
                self.assertEqual(validate_broker_clock_sample(
                    utc_epoch_s=utc,
                    broker_wall_epoch_s=utc + offset * 60,
                    previous_declared_offset_minutes=offset,
                    current_declared_offset_minutes=offset,
                    offset_change_authorized=False), OffsetDecision.MATCH)
                self.assertEqual(validate_broker_clock_sample(
                    utc_epoch_s=utc,
                    broker_wall_epoch_s=utc + offset * 60,
                    previous_declared_offset_minutes=-offset,
                    current_declared_offset_minutes=offset,
                    offset_change_authorized=False), OffsetDecision.MISMATCH)

if __name__ == "__main__":
    unittest.main()
