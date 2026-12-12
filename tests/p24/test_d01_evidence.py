"""Synthetic tests only: no network, credentials, or orders."""
import unittest
import json
import datetime as dt
from scripts.verify_d01_evidence import verify, reject_duplicate_keys, reject_nonstandard_constant


def sample():
    item = {
        "observed_at_utc": "2026-11-30T08:00:00Z",
        "market_data_read_only": True,
        "timestamp_origin_verified": True,
        "credential_scope_verified": True,
        "evidence_reference": "redacted-local-observation-001",
    }
    return {
        "xchief_mt5_demo": {**item, "observation_source": "owner_local_mt5_read_only", "account_trade_mode": "ACCOUNT_TRADE_MODE_DEMO", "terminal_connected": True, "server_allowlist_verified": True, "session_identity_stable": True, "account_identity_matches_expected": True, "quote_session_matches_account_observation": True, "emergency_stop_disengaged": True, "quote_symbol": "EURUSD", "quote_bid": 1.0800, "quote_ask": 1.0802, "quote_received_at_utc": "2026-11-30T08:00:00Z", "broker_tick_at_utc": "2026-11-30T07:59:20Z"},
        "toobit": dict(item),
        "toobit_sandbox": {
            "account_access_verified": True,
            "virtual_account_mode_read_only_verified": True,
            "demo_only_routing_officially_verified": True,
            "official_evidence_reference": "official-account-specific-proof",
        },
    }


FIXED_NOW = dt.datetime(2026, 11, 30, 8, 0, tzinfo=dt.timezone.utc)


class D01EvidenceTests(unittest.TestCase):
    def test_complete_synthetic_fixture_is_review_only(self):
        self.assertEqual(verify(sample(), now_utc=FIXED_NOW), [])

    def test_mt5_observation_provenance_fail_closed(self):
        for source in (None, "", "synthetic", "public_quote", True):
            with self.subTest(source=source):
                record = sample()
                record["xchief_mt5_demo"]["observation_source"] = source
                self.assertTrue(any("provenance" in e for e in verify(
                    record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))
        record = sample()
        record["xchief_mt5_demo"].pop("observation_source")
        self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"))

    def test_xchief_requires_observed_demo_mode(self):
        for mode in (None, "", "ACCOUNT_TRADE_MODE_REAL", "ACCOUNT_TRADE_MODE_CONTEST", 0, "demo"):
            with self.subTest(mode=mode):
                record = sample()
                if mode is None:
                    record["xchief_mt5_demo"].pop("account_trade_mode")
                else:
                    record["xchief_mt5_demo"]["account_trade_mode"] = mode
                self.assertTrue(any("DEMO account mode" in e for e in verify(record, now_utc=FIXED_NOW)))

    def test_mt5_connection_server_and_symbol_fail_closed(self):
        for field, invalid in (("terminal_connected", False),
                               ("server_allowlist_verified", False),
                               ("quote_symbol", "BTCUSDT")):
            with self.subTest(field=field):
                record = sample()
                record["xchief_mt5_demo"][field] = invalid
                self.assertTrue(any(field in e or "EURUSD quote identity" in e
                                    for e in verify(record, now_utc=FIXED_NOW)))
                record["xchief_mt5_demo"].pop(field)
                self.assertTrue(verify(record, now_utc=FIXED_NOW))

    def test_account_switch_or_reconnect_without_fresh_identity_blocks(self):
        for field in ("session_identity_stable", "account_identity_matches_expected"):
            for value in (False, None, "true", 1):
                with self.subTest(field=field, value=value):
                    record = sample()
                    record["xchief_mt5_demo"][field] = value
                    self.assertTrue(any(field in e for e in verify(
                        record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))
            record = sample()
            record["xchief_mt5_demo"].pop(field)
            self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"))

    def test_quote_session_binding_rejects_reconnect_or_account_switch(self):
        # A fresh quote from a different MT5 login/session cannot validate the observed DEMO account.
        for value in (False, None, 0, 1, "true"):
            with self.subTest(value=value):
                record = sample()
                record["xchief_mt5_demo"]["quote_session_matches_account_observation"] = value
                self.assertTrue(any("quote_session_matches_account_observation" in error
                                    for error in verify(record, now_utc=FIXED_NOW,
                                                        venue="xchief_mt5_demo")))
        record = sample()
        record["xchief_mt5_demo"].pop("quote_session_matches_account_observation")
        self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"))

    def test_emergency_stop_evidence_fail_closed(self):
        for value in (False, None, 0, 1, "true"):
            with self.subTest(value=value):
                record = sample()
                record["xchief_mt5_demo"]["emergency_stop_disengaged"] = value
                self.assertTrue(any("emergency_stop_disengaged" in error for error in
                                    verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))
        record = sample()
        record["xchief_mt5_demo"].pop("emergency_stop_disengaged")
        self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"))

    def test_mt5_bid_ask_must_be_real_finite_and_ordered(self):
        for bid, ask in ((None, 1.08), (1.08, None), (0, 1.08),
                         (1.08, -1), (1.09, 1.08), (float("nan"), 1.08),
                         (1.08, float("inf")), (10**500, 10**501), (True, 1.08),
                         ("1.08", 1.09)):
            with self.subTest(bid=bid, ask=ask):
                record = sample()
                record["xchief_mt5_demo"]["quote_bid"] = bid
                record["xchief_mt5_demo"]["quote_ask"] = ask
                self.assertTrue(any("invalid EURUSD bid/ask" in e for e in
                                    verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))
        record = sample()
        record["xchief_mt5_demo"]["quote_ask"] = record["xchief_mt5_demo"]["quote_bid"]
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"), [])

    def test_quote_receipt_cannot_precede_account_observation(self):
        record = sample()
        record["xchief_mt5_demo"]["observed_at_utc"] = "2026-11-30T08:00:00Z"
        record["xchief_mt5_demo"]["quote_received_at_utc"] = "2026-11-30T07:59:30Z"
        self.assertTrue(any("quote receipt predates account observation" in e
                            for e in verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))

    def test_broker_tick_time_independent_of_fresh_receipt(self):
        for stamp in (None, "", "2026-11-30T07:54:59Z",
                      "2026-11-30T08:00:01Z", "2026-11-30T07:59:20+03:30"):
            with self.subTest(stamp=stamp):
                record = sample()
                record["xchief_mt5_demo"]["broker_tick_at_utc"] = stamp
                errors = verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")
                self.assertTrue(any("broker EURUSD tick" in error for error in errors))
        record = sample()
        record["xchief_mt5_demo"]["broker_tick_at_utc"] = "2026-11-30T07:59:20Z"
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"), [])
        record = sample()
        record["xchief_mt5_demo"]["broker_tick_at_utc"] = "2026-11-30T08:00:01Z"
        self.assertTrue(any("broker tick postdates quote receipt" in error for error
                            in verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))

    def test_mt5_quote_timestamp_freshness_fail_closed(self):
        for stamp in (None, "", "2026-11-30T07:54:59Z",
                      "2026-11-30T08:00:01Z", "2026-11-30T07:59:30"):
            with self.subTest(stamp=stamp):
                record = sample()
                record["xchief_mt5_demo"]["quote_received_at_utc"] = stamp
                self.assertTrue(any("EURUSD quote" in e
                                    for e in verify(record, now_utc=FIXED_NOW)))
        record = sample()
        record["xchief_mt5_demo"]["observed_at_utc"] = "2026-11-30T07:55:00Z"
        record["xchief_mt5_demo"]["quote_received_at_utc"] = "2026-11-30T07:55:00Z"
        record["xchief_mt5_demo"]["broker_tick_at_utc"] = "2026-11-30T07:55:00Z"
        self.assertEqual(verify(record, now_utc=FIXED_NOW), [])

    def test_mt5_account_observation_must_be_fresh_even_with_fresh_quote(self):
        for stamp in ("2026-11-30T07:54:59Z", "2026-11-29T08:00:00Z"):
            with self.subTest(stamp=stamp):
                record = sample()
                record["xchief_mt5_demo"]["observed_at_utc"] = stamp
                self.assertTrue(any("stale or future observation" in e for e in
                                    verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo")))
        record = sample()
        record["xchief_mt5_demo"]["observed_at_utc"] = "2026-11-30T07:55:00Z"
        record["xchief_mt5_demo"]["quote_received_at_utc"] = "2026-11-30T07:55:00Z"
        record["xchief_mt5_demo"]["broker_tick_at_utc"] = "2026-11-30T07:55:00Z"
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"), [])
        # Toobit remains independently governed by its existing observation window.
        record = sample()
        record["toobit"]["observed_at_utc"] = "2026-11-29T08:00:00Z"
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="toobit"), [])

    def test_venue_scoped_review_does_not_inherit_other_venue_blocker(self):
        record = sample()
        record.pop("toobit")
        record.pop("toobit_sandbox")
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"), [])
        self.assertTrue(verify(record, now_utc=FIXED_NOW))
        record = sample()
        record.pop("xchief_mt5_demo")
        self.assertEqual(verify(record, now_utc=FIXED_NOW, venue="toobit"), [])
        self.assertTrue(verify(record, now_utc=FIXED_NOW))

    def test_scoped_xchief_still_fails_closed_for_wrong_mode(self):
        record = sample()
        record["xchief_mt5_demo"]["account_trade_mode"] = "ACCOUNT_TRADE_MODE_REAL"
        self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="xchief_mt5_demo"))
        with self.assertRaises(ValueError):
            verify(record, now_utc=FIXED_NOW, venue="unknown")

    def test_missing_sandbox_blocks_external_demo(self):
        record = sample()
        record["toobit_sandbox"]["account_access_verified"] = False
        self.assertTrue(any("local paper" in e for e in verify(record, now_utc=FIXED_NOW)))

    def test_public_quotes_and_account_access_cannot_substitute_demo_mode_or_routing(self):
        for field in ("virtual_account_mode_read_only_verified",
                      "demo_only_routing_officially_verified"):
            for value in (None, False, 1, "true"):
                with self.subTest(field=field, value=value):
                    record = sample()
                    record["toobit_sandbox"][field] = value
                    self.assertTrue(any("local paper" in e for e in
                                        verify(record, now_utc=FIXED_NOW, venue="toobit")))
            record = sample()
            record["toobit_sandbox"].pop(field)
            self.assertTrue(verify(record, now_utc=FIXED_NOW, venue="toobit"))

    def test_blank_or_nontext_official_sandbox_reference_blocks(self):
        for reference in ("", "   ", 123, None):
            with self.subTest(reference=reference):
                record = sample()
                record["toobit_sandbox"]["official_evidence_reference"] = reference
                self.assertTrue(any("local paper" in e for e in verify(record, now_utc=FIXED_NOW)))

    def test_missing_read_only_scope_blocks(self):
        record = sample()
        record["toobit"]["credential_scope_verified"] = False
        self.assertTrue(verify(record, now_utc=FIXED_NOW))

    def test_naive_and_offset_timestamps_block(self):
        for stamp in ("2026-11-30T03:00:00", "2026-11-30T06:30:00+03:30", "unknown"):
            with self.subTest(stamp=stamp):
                record = sample()
                record["xchief_mt5_demo"]["observed_at_utc"] = stamp
                self.assertTrue(verify(record, now_utc=FIXED_NOW))

    def test_stale_and_future_observations_fail_closed(self):
        now = dt.datetime(2026, 11, 30, 8, 0, tzinfo=dt.timezone.utc)
        for stamp in ("2026-11-28T08:00:00Z", "2026-11-30T08:00:01Z"):
            with self.subTest(stamp=stamp):
                record = sample()
                record["toobit"]["observed_at_utc"] = stamp
                self.assertTrue(any("stale or future" in e for e in verify(record, now_utc=now)))
        self.assertEqual(verify(sample(), now_utc=now), [])

    def test_age_boundary_exactly_24_hours_is_reviewable_but_older_is_blocked(self):
        record = sample()
        record["toobit"]["observed_at_utc"] = "2026-11-29T08:00:00Z"
        self.assertEqual(verify(record, now_utc=FIXED_NOW), [])
        record["toobit"]["observed_at_utc"] = "2026-11-29T07:59:59Z"
        self.assertTrue(any("stale or future" in e for e in verify(record, now_utc=FIXED_NOW)))

    def test_both_venues_require_explicit_true_for_each_read_only_claim(self):
        for venue in ("xchief_mt5_demo", "toobit"):
            for field in ("market_data_read_only", "timestamp_origin_verified", "credential_scope_verified"):
                for value in (False, None, 1, "true"):
                    with self.subTest(venue=venue, field=field, value=value):
                        record = sample()
                        record[venue][field] = value
                        self.assertTrue(any(field in e for e in verify(record, now_utc=FIXED_NOW)))

    def test_duplicate_json_keys_rejected_at_all_nesting_levels(self):
        for payload in (
            '{"xchief_mt5_demo": {}, "xchief_mt5_demo": {}}',
            '{"xchief_mt5_demo": {"account_trade_mode": "ACCOUNT_TRADE_MODE_REAL", "account_trade_mode": "ACCOUNT_TRADE_MODE_DEMO"}}',
            '{"toobit_sandbox": {"account_access_verified": false, "account_access_verified": true}}',
        ):
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(ValueError, "duplicate JSON evidence key"):
                    json.loads(payload, object_pairs_hook=reject_duplicate_keys)

    def test_nonstandard_json_numbers_fail_closed(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value):
                payload = '{"xchief_mt5_demo": {"quote_bid": ' + value + '}}'
                with self.assertRaisesRegex(ValueError, "nonstandard JSON evidence number"):
                    json.loads(payload, object_pairs_hook=reject_duplicate_keys,
                               parse_constant=reject_nonstandard_constant)

    def test_distinct_json_keys_still_parse(self):
        self.assertEqual(json.loads('{"a": 1, "b": {"c": true}}',
                                    object_pairs_hook=reject_duplicate_keys),
                         {"a": 1, "b": {"c": True}})

    def test_malformed_root_fails_closed(self):
        for value in (None, [], "invalid", 0):
            with self.subTest(value=value):
                self.assertEqual(verify(value, now_utc=FIXED_NOW), ["root must be an object"])

    def test_no_venue_evidence_blocks(self):
        self.assertTrue(verify({}, now_utc=FIXED_NOW))


if __name__ == "__main__":
    unittest.main()
