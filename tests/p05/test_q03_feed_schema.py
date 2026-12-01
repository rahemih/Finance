"""Q03 deterministic, synthetic-only validation tests."""
import unittest
from scripts.q03_feed_schema import Quote, Quarantined, parse_quote


BASE = {"venue": "synthetic", "symbol": "EURUSD", "bid": "1.0100", "ask": "1.0102", "timestamp_ms": 123456789}


class QuoteSchemaTests(unittest.TestCase):
    def test_valid(self):
        result = parse_quote(BASE)
        self.assertIsInstance(result, Quote)
        self.assertEqual(str(result.bid), "1.0100")

    def test_quarantine(self):
        cases = [
            (None, "invalid_shape"),
            ({**BASE, "secret": "x"}, "invalid_fields"),
            ({**BASE, "venue": " "}, "invalid_identity"),
            ({**BASE, "venue": "synthetic\nother"}, "invalid_identity"),
            ({**BASE, "symbol": "EUR\x00USD"}, "invalid_identity"),
            ({**BASE, "symbol": "EUR/USD"}, "invalid_identity"),
            ({**BASE, "venue": "---"}, "invalid_identity"),
            ({**BASE, "symbol": ".EURUSD"}, "invalid_identity"),
            ({**BASE, "symbol": "EUR.USD"}, None),
            ({**BASE, "venue": "A" * 65}, "invalid_identity"),
            ({**BASE, "symbol": "A" * 100000}, "invalid_identity"),
            ({**BASE, "timestamp_ms": True}, "invalid_timestamp"),
            ({**BASE, "timestamp_ms": -1}, "invalid_timestamp"),
            ({**BASE, "timestamp_ms": 0}, "invalid_timestamp"),
            ({**BASE, "timestamp_ms": "123456789"}, "invalid_timestamp"),
            ({**BASE, "timestamp_ms": 2**63}, "invalid_timestamp"),
            ({**BASE, "timestamp_ms": 2**63 - 1}, None),
            ({**BASE, "bid": True}, "invalid_price"),
            ({**BASE, "bid": 1}, "invalid_price"),
            ({**BASE, "ask": 1.0102}, "invalid_price"),
            ({**BASE, "bid": None}, "invalid_price"),
            ({**BASE, "bid": float("nan")}, "invalid_price"),
            ({**BASE, "ask": "Infinity"}, "invalid_price"),
            ({**BASE, "bid": "-1"}, "invalid_price"),
            ({**BASE, "bid": "0"}, "invalid_price"),
            ({**BASE, "ask": "0.000000000000000000"}, "invalid_price"),
            ({**BASE, "bid": "1e999999999"}, "invalid_price"),
            ({**BASE, "bid": " 1.0100"}, "invalid_price"),
            ({**BASE, "ask": "1.0102 "}, "invalid_price"),
            ({**BASE, "bid": "+1.0100"}, "invalid_price"),
            ({**BASE, "ask": "1,0102"}, "invalid_price"),
            ({**BASE, "bid": "1.0\\n"}, "invalid_price"),
            ({**BASE, "ask": "1..0102"}, "invalid_price"),
            ({**BASE, "bid": "1" * 10000}, "invalid_price"),
            ({**BASE, "ask": "1.0000000000000000000"}, "invalid_price"),
            ({**BASE, "bid": "1.0103"}, "crossed_market"),
        ]
        for value, reason in cases:
            with self.subTest(reason=reason, value=value):
                if reason is None:
                    self.assertIsInstance(parse_quote(value), Quote)
                else:
                    self.assertEqual(parse_quote(value), Quarantined(reason))


if __name__ == "__main__":
    unittest.main()
