"""Q03 offline boundary contract: reject ambiguous input types without mutation."""
import unittest

from scripts.q03_feed_schema import Quote, Quarantined, parse_quote


BASE = {
    "venue": "synthetic",
    "symbol": "EURUSD",
    "bid": "1.0100",
    "ask": "1.0102",
    "timestamp_ms": 123456789,
}


class QuoteBoundaryContractTests(unittest.TestCase):
    def test_exact_decimal_and_input_unchanged(self):
        raw = dict(BASE)
        result = parse_quote(raw)
        self.assertIsInstance(result, Quote)
        self.assertEqual((str(result.bid), str(result.ask)), ("1.0100", "1.0102"))
        self.assertEqual(raw, BASE)

    def test_ambiguous_types_fail_closed_without_mutating_input(self):
        cases = (
            ("timestamp_ms", "123456789", "invalid_timestamp"),
            ("timestamp_ms", 123456789.0, "invalid_timestamp"),
            ("timestamp_ms", False, "invalid_timestamp"),
            ("bid", 1.01, "invalid_price"),
            ("ask", 0, "invalid_price"),
            ("ask", "-0", "invalid_price"),
            ("bid", "NaN", "invalid_price"),
            ("symbol", 123, "invalid_identity"),
            ("venue", "synthetic\t", "invalid_identity"),
        )
        for field, value, reason in cases:
            with self.subTest(field=field, value=value):
                raw = {**BASE, field: value}
                before = dict(raw)
                self.assertEqual(parse_quote(raw), Quarantined(reason))
                self.assertEqual(raw, before)

    def test_missing_field_quarantined(self):
        for field in BASE:
            with self.subTest(field=field):
                raw = {k: v for k, v in BASE.items() if k != field}
                self.assertEqual(parse_quote(raw), Quarantined("invalid_fields"))


if __name__ == "__main__":
    unittest.main()
