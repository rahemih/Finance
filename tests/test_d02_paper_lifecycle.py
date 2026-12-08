"""D02 offline synthetic-only tests: no network, broker SDK or credentials."""
import unittest

from scripts.d02_paper_lifecycle import PaperBook, Status


class PaperLifecycleTests(unittest.TestCase):
    def test_string_subclasses_cannot_spoof_venue_side_or_ids(self):
        class Spoof(str):
            pass

        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                for args in (
                    (Spoof(venue), "BUY", "safe", 2),
                    (venue, Spoof("BUY"), "safe", 2),
                    (venue, "BUY", Spoof("safe"), 2),
                ):
                    with self.assertRaises(ValueError):
                        book.create(*args)
                self.assertEqual(book.orders, {})
                order = book.create(venue, "BUY", "safe", 2)
                with self.assertRaises(ValueError):
                    order.apply(Spoof("ack"), "ACK")
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)

    def test_control_character_ids_fail_closed_for_both_paper_venues(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                for invalid in ("id\nnext", "id\tpart", "id\x00part", "id\x7fpart"):
                    with self.assertRaises(ValueError):
                        book.create(venue, "BUY", invalid, 3)
                self.assertEqual(book.orders, {})
                order = book.create(venue, "BUY", "safe-id", 3)
                for invalid in ("evt\nnext", "evt\tpart", "evt\x00part", "evt\x7fpart"):
                    with self.assertRaises(ValueError):
                        order.apply(invalid, "ACK")
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("safe-event", "ACK"), Status.ACKED)

    def test_forged_initial_state_is_rejected_for_both_paper_venues(self):
        from scripts.d02_paper_lifecycle import PaperOrder
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                for kwargs in (
                    {"status": Status.ACKED},
                    {"status": Status.FILLED, "filled": 5},
                    {"filled": 1},
                    {"filled": True},
                    {"seen_events": {"fake": ("ACK", 0)}},
                    {"seen_events": []},
                ):
                    with self.assertRaisesRegex(ValueError, "must start pending"):
                        PaperOrder(venue, "BUY", "forged", 5, **kwargs)
                valid = PaperBook().create(venue, "BUY", "valid", 5)
                self.assertEqual(valid.status, Status.PENDING)
                self.assertEqual(valid.apply("ack", "ACK"), Status.ACKED)

    def test_buy_sell_both_paper_adapters(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    book = PaperBook()
                    order = book.create(venue, side, "same-client", 10)
                    self.assertIs(book.create(venue, side, "same-client", 10), order)
                    self.assertEqual(order.apply("timeout", "ACK_UNKNOWN"), Status.UNKNOWN_ACK)
                    self.assertEqual(order.apply("timeout", "ACK_UNKNOWN"), Status.UNKNOWN_ACK)
                    with self.assertRaises(ValueError):
                        order.apply("retry-new-id", "ACK_UNKNOWN")
                    self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                    self.assertEqual(order.apply("fill-1", "FILL", fill=4), Status.PARTIAL)
                    self.assertEqual(order.apply("fill-1", "FILL", fill=4), Status.PARTIAL)
                    self.assertFalse(order.reconcile(reported_filled=10, reported_status=Status.FILLED))
                    self.assertTrue(order.reconcile(reported_filled=4, reported_status=Status.PARTIAL))
                    self.assertEqual(order.apply("fill-2", "FILL", fill=6), Status.FILLED)
                    self.assertTrue(order.reconcile(reported_filled=10, reported_status=Status.FILLED))
                    with self.assertRaises(ValueError):
                        order.apply("cancel-after-fill", "CANCEL")

    def test_event_ids_are_scoped_per_order_without_cross_order_replay(self):
        # A venue may reuse execution IDs across distinct paper orders.
        # Neither replay nor reconciliation may leak across client IDs.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                buy = book.create(venue, "BUY", "buy-client", 5)
                sell = book.create(venue, "SELL", "sell-client", 7)
                self.assertEqual(buy.apply("ack", "ACK"), Status.ACKED)
                self.assertEqual(sell.apply("ack", "ACK"), Status.ACKED)
                self.assertEqual(buy.apply("execution-1", "FILL", fill=2), Status.PARTIAL)
                self.assertEqual(sell.apply("execution-1", "FILL", fill=3), Status.PARTIAL)
                self.assertEqual(buy.apply("execution-1", "FILL", fill=2), Status.PARTIAL)
                self.assertEqual(sell.apply("execution-1", "FILL", fill=3), Status.PARTIAL)
                with self.assertRaisesRegex(ValueError, "payload collision"):
                    buy.apply("execution-1", "FILL", fill=3)
                self.assertEqual((buy.filled, sell.filled), (2, 3))
                self.assertEqual(len(buy.seen_events), 2)
                self.assertEqual(len(sell.seen_events), 2)
                self.assertTrue(buy.reconcile(reported_filled=2, reported_status=Status.PARTIAL))
                self.assertTrue(sell.reconcile(reported_filled=3, reported_status=Status.PARTIAL))
                self.assertEqual(len(book.orders), 2)

    def test_overfill_after_partial_is_rejected_without_state_mutation(self):
        # A bad incremental fill must not corrupt cumulative reconciliation.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "overfill", 5)
                    order.apply("ack", "ACK")
                    order.apply("partial", "FILL", fill=3)
                    snapshot = (order.status, order.filled, dict(order.seen_events))
                    with self.assertRaisesRegex(ValueError, "invalid synthetic fill"):
                        order.apply("overfill", "FILL", fill=3)
                    self.assertEqual((order.status, order.filled, order.seen_events), snapshot)
                    self.assertTrue(order.reconcile(
                        reported_filled=3, reported_status=Status.PARTIAL
                    ))
                    self.assertEqual(order.apply("final", "FILL", fill=2), Status.FILLED)

    def test_idempotent_create_after_terminal_state_never_restarts_order(self):
        # Repeated client IDs must not create a fresh executable-looking intent.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                for terminal in (Status.FILLED, Status.CANCELLED):
                    with self.subTest(venue=venue, side=side, terminal=terminal):
                        book = PaperBook()
                        order = book.create(venue, side, "terminal-id", 5)
                        order.apply("ack", "ACK")
                        order.apply("partial", "FILL", fill=2)
                        if terminal is Status.FILLED:
                            order.apply("final-fill", "FILL", fill=3)
                        else:
                            order.apply("cancel", "CANCEL")
                        snapshot = (order.status, order.filled, dict(order.seen_events))
                        self.assertIs(book.create(venue, side, "terminal-id", 5), order)
                        self.assertEqual((order.status, order.filled, order.seen_events), snapshot)
                        self.assertEqual(len(book.orders), 1)
                        with self.assertRaisesRegex(ValueError, "client_id collision"):
                            book.create(venue, side, "terminal-id", 6)
                        self.assertEqual((order.status, order.filled, order.seen_events), snapshot)

    def test_delayed_unknown_ack_replay_does_not_regress_resolved_order(self):
        # A duplicate timeout delivered after a valid ACK is only an event replay.
        # It must never roll back an ACKed or partially filled paper order.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "late-timeout", 5)
                    self.assertEqual(order.apply("timeout", "ACK_UNKNOWN"), Status.UNKNOWN_ACK)
                    self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                    self.assertEqual(order.apply("partial", "FILL", fill=2), Status.PARTIAL)
                    snapshot = (order.filled, dict(order.seen_events))
                    self.assertEqual(order.apply("timeout", "ACK_UNKNOWN"), Status.PARTIAL)
                    self.assertEqual((order.filled, order.seen_events), snapshot)
                    self.assertTrue(order.reconcile(
                        reported_filled=2, reported_status=Status.PARTIAL
                    ))

    def test_unknown_ack_retry_is_local_lookup_only(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    book = PaperBook()
                    with self.assertRaisesRegex(ValueError, "external retry forbidden"):
                        book.retry_lookup(venue, side, "missing", 5)
                    self.assertEqual(book.orders, {})
                    order = book.create(venue, side, "known", 5)
                    order.apply("unknown", "ACK_UNKNOWN")
                    self.assertIs(book.retry_lookup(venue, side, "known", 5), order)
                    with self.assertRaisesRegex(ValueError, "client_id collision"):
                        book.retry_lookup(venue, "SELL" if side == "BUY" else "BUY", "known", 5)
                    with self.assertRaisesRegex(ValueError, "invalid paper order"):
                        book.retry_lookup(venue, side, "known", True)
                    self.assertEqual(order.status, Status.UNKNOWN_ACK)
                    self.assertEqual(order.seen_events, {"unknown": ("ACK_UNKNOWN", 0)})
                    self.assertEqual(len(book.orders), 1)

    def test_retry_lookup_requires_unresolved_ack_for_both_paper_venues(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                order = book.create(venue, "BUY", "lookup-state", 3)
                with self.assertRaisesRegex(ValueError, "unresolved ACK"):
                    book.retry_lookup(venue, "BUY", "lookup-state", 3)
                order.apply("unknown", "ACK_UNKNOWN")
                self.assertIs(book.retry_lookup(venue, "BUY", "lookup-state", 3), order)
                order.apply("ack", "ACK")
                with self.assertRaisesRegex(ValueError, "unresolved ACK"):
                    book.retry_lookup(venue, "BUY", "lookup-state", 3)
                self.assertEqual(order.status, Status.ACKED)
                self.assertEqual(len(book.orders), 1)

    def test_unknown_ack_never_counts_as_reconciled(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "unresolved", 5)
                    self.assertFalse(order.reconcile(reported_filled=0, reported_status=Status.PENDING))
                    order.apply("timeout", "ACK_UNKNOWN")
                    self.assertFalse(order.reconcile(reported_filled=0, reported_status=Status.UNKNOWN_ACK))
                    self.assertEqual(order.status, Status.UNKNOWN_ACK)
                    self.assertEqual(order.filled, 0)
                    self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                    self.assertTrue(order.reconcile(reported_filled=0, reported_status=Status.ACKED))

    def test_conflicting_event_id_replay_is_rejected_without_mutation(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                order = PaperBook().create(venue, "BUY", "replay-1", 10)
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                self.assertEqual(order.apply("fill", "FILL", fill=3), Status.PARTIAL)
                self.assertEqual(order.apply("fill", "FILL", fill=3), Status.PARTIAL)
                for action, amount in (("FILL", 4), ("CANCEL", 0), ("ACK", 0)):
                    with self.assertRaisesRegex(ValueError, "payload collision"):
                        order.apply("fill", action, fill=amount)
                self.assertEqual((order.status, order.filled), (Status.PARTIAL, 3))
                self.assertTrue(order.reconcile(reported_filled=3, reported_status=Status.PARTIAL))

    def test_non_fill_payload_must_be_zero_and_not_mutate(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                order = PaperBook().create(venue, "BUY", "strict-payload", 5)
                for payload in (1, -1, True, "0", None):
                    with self.assertRaisesRegex(ValueError, "non-fill event"):
                        order.apply("ack", "ACK", fill=payload)
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                with self.assertRaisesRegex(ValueError, "non-fill event"):
                    order.apply("ack", "ACK", fill=1)
                self.assertEqual(order.status, Status.ACKED)
                self.assertEqual(order.seen_events, {"ack": ("ACK", 0)})

    def test_fill_replay_rejects_bool_and_noninteger_payload_without_mutation(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                order = PaperBook().create(venue, "BUY", "strict-fill", 3)
                order.apply("ack", "ACK")
                self.assertEqual(order.apply("fill-1", "FILL", fill=1), Status.PARTIAL)
                for invalid in (True, 1.0, "1", None):
                    with self.assertRaisesRegex(ValueError, "invalid synthetic fill"):
                        order.apply("fill-1", "FILL", fill=invalid)
                self.assertEqual(order.filled, 1)
                self.assertEqual(order.seen_events["fill-1"], ("FILL", 1))
                self.assertEqual(order.apply("fill-1", "FILL", fill=1), Status.PARTIAL)

    def test_replay_rejects_non_string_action_without_mutation(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                order = PaperBook().create(venue, "BUY", "action-type", 3)
                order.apply("ack", "ACK")
                class Spoof(str):
                    pass
                with self.assertRaises(ValueError):
                    order.apply("ack", Spoof("ACK"))
                self.assertEqual(order.status, Status.ACKED)
                self.assertEqual(order.seen_events, {"ack": ("ACK", 0)})

    def test_new_event_rejects_spoofed_action_without_mutation(self):
        class Spoof(str):
            pass

        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "plain-action", 3)
                    with self.assertRaisesRegex(ValueError, "plain string"):
                        order.apply("forged-ack", Spoof("ACK"))
                    self.assertEqual(order.status, Status.PENDING)
                    self.assertEqual(order.filled, 0)
                    self.assertEqual(order.seen_events, {})
                    self.assertEqual(order.apply("real-ack", "ACK"), Status.ACKED)

    def test_partial_fill_cancel_and_reconcile(self):
        order = PaperBook().create("toobit_local_paper", "SELL", "cancel-1", 5)
        order.apply("ack", "ACK")
        order.apply("partial", "FILL", fill=2)
        self.assertEqual(order.apply("cancel", "CANCEL"), Status.CANCELLED)
        self.assertEqual(order.filled, 2)
        self.assertTrue(order.reconcile(reported_filled=2, reported_status=Status.CANCELLED))
        with self.assertRaises(ValueError):
            order.apply("late-fill", "FILL", fill=3)

    def test_cancel_after_partial_fill_is_terminal_on_both_paper_venues(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "cancel-terminal", 5)
                    order.apply("ack", "ACK")
                    order.apply("partial", "FILL", fill=2)
                    self.assertEqual(order.apply("cancel", "CANCEL"), Status.CANCELLED)
                    self.assertEqual(order.apply("cancel", "CANCEL"), Status.CANCELLED)
                    self.assertTrue(order.reconcile(reported_filled=2, reported_status=Status.CANCELLED))
                    for action, fill in (("FILL", 3), ("ACK", 0), ("CANCEL", 0)):
                        with self.assertRaises(ValueError):
                            order.apply("late-" + action, action, fill=fill)
                    self.assertEqual(order.filled, 2)
                    self.assertEqual(order.status, Status.CANCELLED)
                    self.assertEqual(len(order.seen_events), 3)

    def test_noncanonical_identifiers_fail_before_book_or_event_mutation(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                for bad_id in (" order", "order ", "  ", None, [], {}, 123):
                    with self.assertRaises(ValueError):
                        book.create(venue, "BUY", bad_id, 5)
                self.assertEqual(book.orders, {})
                order = book.create(venue, "BUY", "order", 5)
                for bad_event in (" ack", "ack ", " ", None, [], 123):
                    with self.assertRaises(ValueError):
                        order.apply(bad_event, "ACK")
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)

    def test_existing_client_id_rejects_bool_quantity_before_replay(self):
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                original = book.create(venue, "BUY", "typed-id", 1)
                with self.assertRaisesRegex(ValueError, "invalid paper order"):
                    book.create(venue, "BUY", "typed-id", True)
                self.assertIs(book.orders["typed-id"], original)
                self.assertEqual(original.status, Status.PENDING)
                self.assertEqual(original.seen_events, {})
                self.assertIs(book.create(venue, "BUY", "typed-id", 1), original)

    def test_fail_closed_invalid_inputs_and_collision(self):
        book = PaperBook()
        for venue in ("toobit", "xchief_mt5_demo", ""):
            with self.assertRaises(ValueError):
                book.create(venue, "BUY", "bad", 1)
        with self.assertRaises(ValueError):
            book.create("toobit_local_paper", "BUY", "bad", True)
        order = book.create("toobit_local_paper", "BUY", "id-1", 3)
        with self.assertRaises(ValueError):
            book.create("toobit_local_paper", "SELL", "id-1", 3)
        with self.assertRaises(ValueError):
            order.apply("fill-before-ack", "FILL", fill=1)
        self.assertEqual(order.status, Status.PENDING)
        order.apply("ack", "ACK")
        for amount in (0, -1, True, 4):
            with self.assertRaises(ValueError):
                order.apply(f"bad-{amount}", "FILL", fill=amount)
        self.assertEqual(order.filled, 0)
        self.assertFalse(order.reconcile(reported_filled=True, reported_status=Status.ACKED))


    def test_cross_venue_client_id_collision_never_reuses_order(self):
        # A local paper identifier must never alias a different venue's order.
        for first, second in (
            ("xchief_mt5_paper", "toobit_local_paper"),
            ("toobit_local_paper", "xchief_mt5_paper"),
        ):
            with self.subTest(first=first, second=second):
                book = PaperBook()
                order = book.create(first, "BUY", "shared-id", 4)
                order.apply("ack", "ACK")
                with self.assertRaisesRegex(ValueError, "client_id collision"):
                    book.create(second, "BUY", "shared-id", 4)
                with self.assertRaisesRegex(ValueError, "client_id collision"):
                    book.retry_lookup(second, "BUY", "shared-id", 4)
                self.assertEqual(len(book.orders), 1)
                self.assertIs(book.orders["shared-id"], order)
                self.assertEqual(order.status, Status.ACKED)
                self.assertEqual(order.seen_events, {"ack": ("ACK", 0)})

    def test_nonprinting_unicode_identifiers_fail_closed(self):
        # Zero-width and Unicode line separators must not hide event/client identity.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                for bad_id in ("id\u200bhidden", "id\u2028next", "id\u2060hidden"):
                    with self.assertRaises(ValueError):
                        book.create(venue, "BUY", bad_id, 3)
                self.assertEqual(book.orders, {})
                order = book.create(venue, "BUY", "safe", 3)
                for bad_event in ("evt\u200bhidden", "evt\u2028next", "evt\u2060hidden"):
                    with self.assertRaises(ValueError):
                        order.apply(bad_event, "ACK")
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)

    def test_reconciliation_mismatch_is_read_only_for_both_paper_venues(self):
        # Mismatched or forged observations must not mutate local lifecycle state.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                order = PaperBook().create(venue, "SELL", "reconcile-readonly", 5)
                order.apply("ack", "ACK")
                order.apply("partial", "FILL", fill=2)
                snapshot = (order.status, order.filled, dict(order.seen_events))
                for reported_filled, reported_status in (
                    (5, Status.FILLED), (2, Status.CANCELLED),
                    (True, Status.PARTIAL), (2, "PARTIAL"),
                ):
                    self.assertFalse(order.reconcile(
                        reported_filled=reported_filled,
                        reported_status=reported_status,
                    ))
                    self.assertEqual(
                        (order.status, order.filled, order.seen_events), snapshot
                    )
                self.assertTrue(order.reconcile(
                    reported_filled=2, reported_status=Status.PARTIAL
                ))

    def test_unknown_ack_blocks_fill_and_cancel_until_ack_resolution(self):
        # Ambiguous broker acknowledgement must never imply an executable order.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "ack-gate", 4)
                    self.assertEqual(order.apply("timeout", "ACK_UNKNOWN"), Status.UNKNOWN_ACK)
                    for action, fill in (("FILL", 1), ("CANCEL", 0)):
                        with self.assertRaisesRegex(ValueError, "unsafe or inconsistent"):
                            order.apply("unsafe-" + action, action, fill=fill)
                    self.assertEqual(order.status, Status.UNKNOWN_ACK)
                    self.assertEqual(order.filled, 0)
                    self.assertEqual(order.seen_events, {"timeout": ("ACK_UNKNOWN", 0)})
                    self.assertFalse(order.reconcile(
                        reported_filled=0, reported_status=Status.UNKNOWN_ACK
                    ))
                    self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)
                    self.assertEqual(order.apply("fill", "FILL", fill=4), Status.FILLED)

    def test_terminal_fill_rejects_late_events_without_state_mutation(self):
        # A fully filled paper order must never accept another distinct event.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "terminal-fill", 3)
                    order.apply("ack", "ACK")
                    order.apply("filled", "FILL", fill=3)
                    snapshot = (order.status, order.filled, dict(order.seen_events))
                    for action, fill in (("FILL", 1), ("CANCEL", 0), ("ACK", 0), ("ACK_UNKNOWN", 0)):
                        with self.assertRaises(ValueError):
                            order.apply("late-" + action, action, fill=fill)
                        self.assertEqual((order.status, order.filled, order.seen_events), snapshot)
                    self.assertEqual(order.apply("filled", "FILL", fill=3), Status.FILLED)
                    self.assertTrue(order.reconcile(reported_filled=3, reported_status=Status.FILLED))

    def test_cancel_without_fill_is_terminal_and_reconciles(self):
        # Both paper venues must preserve zero fill after a cancelled ACKed order.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    book = PaperBook()
                    order = book.create(venue, side, "cancel-unfilled", 5)
                    order.apply("ack", "ACK")
                    self.assertEqual(order.apply("cancel", "CANCEL"), Status.CANCELLED)
                    self.assertEqual(order.filled, 0)
                    self.assertTrue(order.reconcile(
                        reported_filled=0, reported_status=Status.CANCELLED
                    ))
                    snapshot = (order.status, order.filled, dict(order.seen_events))
                    for action, fill in (("FILL", 1), ("ACK", 0), ("CANCEL", 0)):
                        with self.assertRaises(ValueError):
                            order.apply("late-" + action, action, fill=fill)
                    self.assertEqual((order.status, order.filled, order.seen_events), snapshot)
                    self.assertIs(book.create(venue, side, "cancel-unfilled", 5), order)
                    with self.assertRaisesRegex(ValueError, "unresolved ACK"):
                        book.retry_lookup(venue, side, "cancel-unfilled", 5)

    def test_confusable_unicode_ids_fail_closed_for_both_paper_venues(self):
        # Printable homoglyphs must not alias ASCII client or event IDs.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            with self.subTest(venue=venue):
                book = PaperBook()
                for bad_id in ("ordеr", "ｏｒｄｅｒ", "orderé"):
                    with self.assertRaises(ValueError):
                        book.create(venue, "BUY", bad_id, 3)
                self.assertEqual(book.orders, {})
                order = book.create(venue, "BUY", "order", 3)
                for bad_event in ("аck", "ａｃｋ", "acké"):
                    with self.assertRaises(ValueError):
                        order.apply(bad_event, "ACK")
                self.assertEqual(order.status, Status.PENDING)
                self.assertEqual(order.seen_events, {})
                self.assertEqual(order.apply("ack", "ACK"), Status.ACKED)

    def test_delayed_ack_preserves_partial_fill_on_both_paper_venues(self):
        # Align the offline ACK contract with cumulative-fill evidence in #549.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "late-ack", 5)
                    order.apply("ack-initial", "ACK")
                    order.apply("partial", "FILL", fill=2)
                    self.assertEqual(order.apply("ack-delayed", "ACK"), Status.PARTIAL)
                    self.assertEqual(order.filled, 2)
                    self.assertEqual(order.apply("ack-delayed", "ACK"), Status.PARTIAL)
                    self.assertTrue(order.reconcile(
                        reported_filled=2, reported_status=Status.PARTIAL
                    ))
                    self.assertEqual(order.apply("complete", "FILL", fill=3), Status.FILLED)
                    with self.assertRaises(ValueError):
                        order.apply("ack-after-terminal", "ACK")

    def test_late_ack_event_collision_preserves_partial_fill(self):
        # A late ACK can be idempotent, but its event ID cannot be reused
        # for a different action or quantity after partial execution.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "late-ack-collision", 5)
                    order.apply("ack-1", "ACK")
                    order.apply("fill-1", "FILL", fill=2)
                    self.assertEqual(order.apply("ack-2", "ACK"), Status.PARTIAL)
                    snapshot = (order.status, order.filled, dict(order.seen_events))
                    for action, fill in (("FILL", 1), ("CANCEL", 0), ("ACK_UNKNOWN", 0)):
                        with self.assertRaisesRegex(ValueError, "payload collision"):
                            order.apply("ack-2", action, fill=fill)
                        self.assertEqual(
                            (order.status, order.filled, order.seen_events), snapshot
                        )
                    self.assertEqual(order.apply("ack-2", "ACK"), Status.PARTIAL)
                    self.assertTrue(order.reconcile(
                        reported_filled=2, reported_status=Status.PARTIAL
                    ))

    def test_interleaved_orders_are_isolated_across_paper_venues(self):
        # The same event ID on different orders is not a global replay/collision.
        book = PaperBook()
        forex = book.create("xchief_mt5_paper", "BUY", "forex-buy", 5)
        crypto = book.create("toobit_local_paper", "SELL", "crypto-sell", 7)
        self.assertEqual(forex.apply("ack", "ACK_UNKNOWN"), Status.UNKNOWN_ACK)
        self.assertEqual(crypto.apply("ack", "ACK"), Status.ACKED)
        self.assertEqual(crypto.apply("fill", "FILL", fill=3), Status.PARTIAL)
        self.assertEqual(forex.status, Status.UNKNOWN_ACK)
        self.assertEqual(forex.filled, 0)
        self.assertIs(book.retry_lookup("xchief_mt5_paper", "BUY", "forex-buy", 5), forex)
        self.assertEqual(forex.apply("resolved", "ACK"), Status.ACKED)
        self.assertEqual(forex.apply("fill", "FILL", fill=5), Status.FILLED)
        self.assertEqual(crypto.apply("cancel", "CANCEL"), Status.CANCELLED)
        self.assertEqual((forex.filled, crypto.filled), (5, 3))
        self.assertTrue(forex.reconcile(reported_filled=5, reported_status=Status.FILLED))
        self.assertTrue(crypto.reconcile(reported_filled=3, reported_status=Status.CANCELLED))
        self.assertEqual(len(book.orders), 2)

    def test_overfill_rejection_preserves_partial_state_for_all_paper_sides(self):
        # A rejected overfill must never change cumulative fill or event replay history.
        for venue in ("xchief_mt5_paper", "toobit_local_paper"):
            for side in ("BUY", "SELL"):
                with self.subTest(venue=venue, side=side):
                    order = PaperBook().create(venue, side, "overfill-guard", 5)
                    order.apply("ack", "ACK")
                    order.apply("partial", "FILL", fill=3)
                    before = (order.status, order.filled, dict(order.seen_events))
                    for invalid in (0, -1, 3, 6, True, 2.0):
                        with self.assertRaises(ValueError):
                            order.apply("bad-overfill", "FILL", fill=invalid)
                        self.assertEqual(
                            (order.status, order.filled, order.seen_events), before
                        )
                    self.assertEqual(order.apply("remaining", "FILL", fill=2), Status.FILLED)
                    self.assertTrue(order.reconcile(
                        reported_filled=5, reported_status=Status.FILLED
                    ))

if __name__ == "__main__":
    unittest.main()
