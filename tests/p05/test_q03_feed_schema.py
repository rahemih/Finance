"""Q03 deterministic, synthetic-only validation tests."""
import unittest
from collections.abc import Mapping
from scripts.q03_feed_schema import Quote, Quarantined, parse_quote, parse_toobit_public_book_ticker


BASE = {"venue": "synthetic", "symbol": "EURUSD", "bid": "1.0100", "ask": "1.0102", "timestamp_ms": 123456789}


class QuoteSchemaTests(unittest.TestCase):
    def test_valid(self):
        result = parse_quote(BASE)
        self.assertIsInstance(result, Quote)
        self.assertEqual(str(result.bid), "1.0100")


    def test_hostile_mapping_is_quarantined_without_propagating(self):
        class RaisingKeys(Mapping):
            def __iter__(self):
                raise RuntimeError("untrusted key iteration")
            def __len__(self):
                return 5
            def __getitem__(self, key):
                return BASE[key]

        class RaisingLookup(Mapping):
            def __iter__(self):
                return iter(BASE)
            def __len__(self):
                return len(BASE)
            def __getitem__(self, key):
                raise RuntimeError("untrusted lookup")

        class RaisingLength(Mapping):
            def __iter__(self):
                return iter(BASE)
            def __len__(self):
                raise RuntimeError("untrusted mapping length")
            def __getitem__(self, key):
                return BASE[key]

        class UnhashableKey(Mapping):
            def __iter__(self):
                return iter(([1],))
            def __len__(self):
                return 1
            def __getitem__(self, key):
                return "unused"

        for raw in (RaisingKeys(), RaisingLookup(), RaisingLength(), UnhashableKey()):
            with self.subTest(mapping=type(raw).__name__):
                self.assertEqual(parse_quote(raw), Quarantined("invalid_fields"))

    def test_equal_bid_ask_and_input_immutability(self):
        raw = {**BASE, "ask": BASE["bid"]}
        snapshot = raw.copy()
        first = parse_quote(raw)
        second = parse_quote(raw)
        self.assertIsInstance(first, Quote)
        self.assertEqual(first, second)
        self.assertEqual(first.bid, first.ask)
        self.assertEqual(raw, snapshot)

    def test_rejects_deceptive_unicode_and_type_subclasses(self):
        class TextSubclass(str):
            pass

        class IntSubclass(int):
            pass

        cases = [
            ({**BASE, "venue": "synthetіc"}, "invalid_identity"),
            ({**BASE, "symbol": "ＥＵＲＵＳＤ"}, "invalid_identity"),
            ({**BASE, "venue": TextSubclass("synthetic")}, "invalid_identity"),
            ({**BASE, "symbol": TextSubclass("EURUSD")}, "invalid_identity"),
            ({**BASE, "timestamp_ms": IntSubclass(123456789)}, "invalid_timestamp"),
            ({**BASE, "bid": TextSubclass("1.0100")}, "invalid_price"),
            ({**BASE, "ask": "１.０１０２"}, "invalid_price"),
        ]
        for raw, reason in cases:
            with self.subTest(raw=raw):
                self.assertEqual(parse_quote(raw), Quarantined(reason))


    def test_decimal_precision_and_boundary_roundtrip(self):
        # Feed prices must not be rounded through binary floats or locale parsing.
        raw = {**BASE, "bid": "0.000000000000000001",
               "ask": "999999999999999999.999999999999999999"}
        snapshot = raw.copy()
        quote = parse_quote(raw)
        self.assertIsInstance(quote, Quote)
        self.assertEqual(format(quote.bid, "f"), raw["bid"])
        self.assertEqual(format(quote.ask, "f"), raw["ask"])
        self.assertEqual(parse_quote(raw), quote)
        self.assertEqual(raw, snapshot)

    def test_decimal_context_does_not_change_feed_decisions(self):
        # Caller precision settings must not round or alter quote acceptance.
        from decimal import localcontext
        raw = {**BASE, "bid": "0.000000000000000001",
               "ask": "999999999999999999.999999999999999999"}
        with localcontext() as ctx:
            ctx.prec = 2
            accepted = parse_quote(raw)
            crossed = parse_quote({**raw, "bid": raw["ask"], "ask": raw["bid"]})
        self.assertIsInstance(accepted, Quote)
        self.assertEqual(format(accepted.bid, "f"), raw["bid"])
        self.assertEqual(format(accepted.ask, "f"), raw["ask"])
        self.assertEqual(crossed, Quarantined("crossed_market"))

    def test_fail_closed_repeated_invalid_observations_do_not_mutate_input(self):
        # A rejected feed observation must never become valid through parser side effects.
        cases = [
            ({**BASE, "bid": "1.0103"}, "crossed_market"),
            ({**BASE, "timestamp_ms": 0}, "invalid_timestamp"),
            ({**BASE, "symbol": "EUR/USD"}, "invalid_identity"),
            ({**BASE, "ask": "NaN"}, "invalid_price"),
        ]
        for raw, reason in cases:
            with self.subTest(reason=reason):
                original = raw.copy()
                for _ in range(3):
                    self.assertEqual(parse_quote(raw), Quarantined(reason))
                    self.assertEqual(raw, original)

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


    def test_toobit_public_btcusdt_book_ticker_is_read_only_and_deterministic(self):
        raw = {"t": 1700000000123, "s": "BTCUSDT", "b": "42000.10",
               "bq": "0.25", "a": "42000.20", "aq": "0.40"}
        before = raw.copy()
        first = parse_toobit_public_book_ticker(raw)
        second = parse_toobit_public_book_ticker(raw)
        self.assertIsInstance(first, Quote)
        self.assertEqual(first, second)
        self.assertEqual((first.venue, first.symbol, str(first.bid), str(first.ask),
                          first.timestamp_ms),
                         ("toobit_public", "BTCUSDT", "42000.10", "42000.20", 1700000000123))
        self.assertEqual(raw, before)

    def test_toobit_public_rest_array_response_accepts_exactly_one_row(self):
        row = {"t": 1700000000123, "s": "BTCUSDT", "b": "42000.10",
               "bq": "0.25", "a": "42000.20", "aq": "0.40"}
        result = parse_toobit_public_book_ticker([row])
        self.assertIsInstance(result, Quote)
        self.assertEqual((result.venue, result.symbol, result.timestamp_ms),
                         ("toobit_public", "BTCUSDT", 1700000000123))
        self.assertEqual(row["b"], "42000.10")

    def test_toobit_public_rest_array_rejects_empty_or_ambiguous_rows(self):
        row = {"t": 1700000000123, "s": "BTCUSDT", "b": "42000.10",
               "bq": "0.25", "a": "42000.20", "aq": "0.40"}
        self.assertEqual(parse_toobit_public_book_ticker([]),
                         Quarantined("invalid_response_cardinality"))
        self.assertEqual(parse_toobit_public_book_ticker([row, row]),
                         Quarantined("invalid_response_cardinality"))

    def test_toobit_public_book_ticker_rejects_wrong_symbol_shape_and_empty_side(self):
        base = {"t": 1700000000123, "s": "BTCUSDT", "b": "42000.10",
                "bq": "0.25", "a": "42000.20", "aq": "0.40"}
        cases = (
            ({**base, "s": "BTC-SWAP-USDT"}, "invalid_identity"),
            ({**base, "s": "btcusdt"}, "invalid_identity"),
            ({**base, "bq": "0"}, "invalid_quantity"),
            ({**base, "aq": "NaN"}, "invalid_quantity"),
            ({**base, "t": True}, "invalid_timestamp"),
            ({**base, "a": "42000.00"}, "crossed_market"),
            ({k: v for k, v in base.items() if k != "aq"}, "invalid_fields"),
            ({**base, "apiKey": "must-not-be-accepted"}, "invalid_fields"),
        )
        for raw, reason in cases:
            with self.subTest(reason=reason, raw=raw):
                self.assertEqual(parse_toobit_public_book_ticker(raw), Quarantined(reason))



    def test_toobit_public_book_ticker_quarantines_hostile_mappings(self):
        base = {"t": 1700000000123, "s": "BTCUSDT", "b": "42000.10",
                "bq": "0.25", "a": "42000.20", "aq": "0.40"}

        class RaisingKeys(Mapping):
            def __iter__(self):
                raise RuntimeError("untrusted key iteration")
            def __len__(self):
                return 6
            def __getitem__(self, key):
                return base[key]

        class RaisingLength(Mapping):
            def __iter__(self):
                return iter(base)
            def __len__(self):
                raise RuntimeError("untrusted mapping length")
            def __getitem__(self, key):
                return base[key]

        class RaisingLookup(Mapping):
            def __iter__(self):
                return iter(base)
            def __len__(self):
                return len(base)
            def __getitem__(self, key):
                raise RuntimeError("untrusted field lookup")

        for raw in (RaisingKeys(), RaisingLength(), RaisingLookup()):
            with self.subTest(mapping=type(raw).__name__):
                self.assertEqual(parse_toobit_public_book_ticker(raw),
                                 Quarantined("invalid_fields"))


if __name__ == "__main__":
    unittest.main()
