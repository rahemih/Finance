"""Offline D01 MT5 collector tests: no network or installed MT5 dependency."""
import datetime as dt
import unittest
from types import SimpleNamespace
from scripts.d01_mt5_local_snapshot import snapshot as _snapshot


def snapshot(mt5, allowed_servers, *, expected_login=101, **kwargs):
    """Use a fixed synthetic owner-local identity in offline test fixtures."""
    return _snapshot(mt5, allowed_servers, expected_login=expected_login, **kwargs)

UTC = dt.datetime(2026, 12, 10, 5, 0, tzinfo=dt.timezone.utc)


class FakeMT5:
    def __init__(self, mode=0, connected=True, server="approved-demo", switch=False,
                 bid=1.08, ask=1.081, tick_time=1796878800, login=101):
        self.mode, self.connected, self.server = mode, connected, server
        self.switch, self.bid, self.ask = switch, bid, ask
        self.tick_time, self.login = tick_time, login
        self.calls = 0

    def account_info(self):
        self.calls += 1
        return SimpleNamespace(trade_mode=self.mode, server=self.server,
                               login=self.login if self.calls == 1 or not self.switch else 202)

    def terminal_info(self):
        return SimpleNamespace(connected=self.connected)

    def symbol_info_tick(self, symbol):
        assert symbol == "EURUSD"
        return SimpleNamespace(bid=self.bid, ask=self.ask, time=self.tick_time)


class LocalSnapshotTests(unittest.TestCase):
    def test_broker_observation_exceptions_do_not_disclose_private_values(self):
        # MT5 Python bindings may include account/server details in exceptions.
        # Fail closed with fixed messages at both initial and second reads.
        for fail_at in ("initial", "quote", "second"):
            class FailingMT5(FakeMT5):
                def account_info(self):
                    if fail_at == "initial" or (fail_at == "second" and self.calls == 1):
                        raise RuntimeError("PRIVATE_LOGIN_101 PRIVATE_SERVER")
                    return super().account_info()

                def symbol_info_tick(self, symbol):
                    if fail_at == "quote":
                        raise RuntimeError("PRIVATE_LOGIN_101 PRIVATE_SERVER")
                    return super().symbol_info_tick(symbol)

            with self.subTest(fail_at=fail_at):
                with self.assertRaises(RuntimeError) as caught:
                    snapshot(FailingMT5(), {"approved-demo"}, clock=lambda: UTC)
                self.assertIn("BLOCKED:", str(caught.exception))
                self.assertNotIn("PRIVATE_LOGIN_101", str(caught.exception))
                self.assertNotIn("PRIVATE_SERVER", str(caught.exception))

    def test_owner_local_cli_emits_sanitized_read_only_evidence(self):
        # Exercise the actual CLI boundary with synthetic MT5, not a broker.
        import io
        import json
        import sys
        from contextlib import redirect_stdout
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main

        terminal = FakeMT5(tick_time=int(dt.datetime.now(dt.timezone.utc).timestamp()))
        fake_module = SimpleNamespace(
            initialize=lambda: True, shutdown=lambda: None,
            account_info=terminal.account_info,
            terminal_info=terminal.terminal_info,
            symbol_info_tick=terminal.symbol_info_tick,
        )
        def private_read(path, *args, **kwargs):
            if str(path) == "private-servers.txt":
                return "approved-demo\n"
            if str(path) == "private-login.txt":
                return "101\n"
            raise OSError("unexpected local path")

        output = io.StringIO()
        with patch.object(sys, "argv", ["d01_mt5_local_snapshot.py",
                          "--server-allowlist-file", "private-servers.txt",
                          "--expected-login-file", "private-login.txt"]), \
             patch("pathlib.Path.read_text", autospec=True, side_effect=private_read), \
             patch.dict(sys.modules, {"MetaTrader5": fake_module}), \
             redirect_stdout(output):
            main()
        payload = json.loads(output.getvalue())["xchief_mt5_demo"]
        self.assertEqual(payload["account_trade_mode"], "ACCOUNT_TRADE_MODE_DEMO")
        self.assertTrue(payload["account_identity_matches_expected"])
        self.assertTrue(payload["terminal_connected"])
        self.assertEqual(payload["quote_symbol"], "EURUSD")
        self.assertIn("broker_tick_at_utc", payload)
        self.assertIn("quote_received_at_utc", payload)
        self.assertFalse(payload["credential_scope_verified"])
        self.assertFalse(payload["timestamp_origin_verified"])
        self.assertNotIn("101", output.getvalue())
        self.assertNotIn("approved-demo", output.getvalue())

    def test_owner_local_cli_account_switch_fails_without_emitting_evidence(self):
        # Exercise the actual CLI with a synthetic mid-read account switch.
        # Neither an apparently valid first DEMO read nor a valid quote may
        # produce an evidence payload after the account identity changes.
        import io
        import sys
        from contextlib import redirect_stdout, redirect_stderr
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main

        terminal = FakeMT5(
            switch=True,
            tick_time=int(dt.datetime.now(dt.timezone.utc).timestamp()),
        )
        fake_module = SimpleNamespace(
            initialize=lambda: True, shutdown=lambda: None,
            account_info=terminal.account_info,
            terminal_info=terminal.terminal_info,
            symbol_info_tick=terminal.symbol_info_tick,
        )
        def private_read(path, *args, **kwargs):
            if str(path) == "private-servers.txt":
                return "approved-demo\n"
            if str(path) == "private-login.txt":
                return "101\n"
            raise OSError("unexpected local path")

        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["d01_mt5_local_snapshot.py",
                          "--server-allowlist-file", "private-servers.txt",
                          "--expected-login-file", "private-login.txt"]), \
             patch("pathlib.Path.read_text", autospec=True, side_effect=private_read), \
             patch.dict(sys.modules, {"MetaTrader5": fake_module}), \
             redirect_stdout(output), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as caught:
                main()
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("BLOCKED: account switch", errors.getvalue())
        for private_value in ("101", "202", "approved-demo"):
            self.assertNotIn(private_value, errors.getvalue())

    def test_mt5_initialize_exception_is_sanitized_without_evidence(self):
        # The installed MT5 binding may raise an exception containing private
        # terminal/account details before any account observation is possible.
        import io
        import sys
        from contextlib import redirect_stdout, redirect_stderr
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main

        def private_read(path, *args, **kwargs):
            if str(path) == "private-servers.txt":
                return "approved-demo\n"
            if str(path) == "private-login.txt":
                return "101\n"
            raise OSError("unexpected local path")

        def unsafe_initialize():
            raise RuntimeError("PRIVATE_LOGIN_101 PRIVATE_SERVER")

        fake_module = SimpleNamespace(initialize=unsafe_initialize)
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["d01_mt5_local_snapshot.py",
                          "--server-allowlist-file", "private-servers.txt",
                          "--expected-login-file", "private-login.txt"]), \
             patch("pathlib.Path.read_text", autospec=True, side_effect=private_read), \
             patch.dict(sys.modules, {"MetaTrader5": fake_module}), \
             redirect_stdout(output), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as caught:
                main()
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("terminal initialization failed", errors.getvalue())
        for secret in ("PRIVATE_LOGIN_101", "PRIVATE_SERVER", "approved-demo"):
            self.assertNotIn(secret, errors.getvalue())

    def test_owner_local_cli_requires_private_expected_identity_file(self):
        # Argument validation must fail before importing MT5 or touching a venue.
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main
        with patch("sys.argv", ["d01_mt5_local_snapshot.py",
                                "--server-allowlist-file", "local-allowlist.txt"]):
            with self.assertRaises(SystemExit) as caught:
                main()
        self.assertEqual(caught.exception.code, 2)

    def test_missing_private_expected_identity_blocks_before_mt5_initialize(self):
        # A missing owner-local identity file must not start a terminal session.
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main

        def local_read(path, *args, **kwargs):
            if str(path) == "private-servers.txt":
                return "approved-demo\n"
            raise OSError("private identity unavailable")

        with patch("sys.argv", ["d01_mt5_local_snapshot.py",
                                "--server-allowlist-file", "private-servers.txt",
                                "--expected-login-file", "private-login.txt"]), \
             patch("pathlib.Path.read_text", autospec=True, side_effect=local_read), \
             patch.dict("sys.modules", {"MetaTrader5": None}):
            with self.assertRaises(SystemExit) as caught:
                main()
        self.assertEqual(caught.exception.code, 2)

    def test_unreadable_private_allowlist_blocks_before_mt5_access(self):
        from unittest.mock import patch
        from scripts.d01_mt5_local_snapshot import main
        with patch("sys.argv", ["d01_mt5_local_snapshot.py",
                                "--server-allowlist-file", "private-servers.txt",
                                "--expected-login-file", "private-login.txt"]), \
             patch("pathlib.Path.read_text", side_effect=OSError("private path")):
            with self.assertRaises(SystemExit) as caught:
                main()
        self.assertEqual(caught.exception.code, 2)

    def test_sanitized_read_only_snapshot_requires_separate_review(self):
        result = snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: UTC, expected_login=101)
        item = result["xchief_mt5_demo"]
        self.assertEqual(item["account_trade_mode"], "ACCOUNT_TRADE_MODE_DEMO")
        self.assertTrue(item["account_identity_matches_expected"])
        self.assertFalse(item["credential_scope_verified"])
        self.assertFalse(item["emergency_stop_disengaged"])
        self.assertNotIn("login", str(result))
        self.assertNotIn("101", str(result))
        self.assertEqual(item["quote_symbol"], "EURUSD")

    def test_owner_local_snapshot_cannot_self_certify_governance(self):
        # A matching private account identity is still only an unreviewed input.
        from scripts.verify_d01_evidence import verify
        observed = snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: UTC,
                            expected_login=101)
        item = observed["xchief_mt5_demo"]
        self.assertTrue(item["account_identity_matches_expected"])
        errors = verify(observed, now_utc=UTC, venue="xchief_mt5_demo")
        for flag in ("timestamp_origin_verified", "credential_scope_verified",
                     "emergency_stop_disengaged"):
            self.assertIs(item[flag], False)
            self.assertTrue(any(flag in error for error in errors))
        self.assertNotIn("101", str(observed))

    def test_private_expected_identity_is_checked_without_disclosure(self):
        matched = snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: UTC,
                           expected_login=101)["xchief_mt5_demo"]
        self.assertTrue(matched["account_identity_matches_expected"])
        self.assertNotIn("101", str(matched))
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account identity does not match"):
            snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: UTC,
                     expected_login=202)
        for invalid in (0, -1, True, "101", 1.5):
            with self.subTest(expected_login=repr(invalid)):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                    snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: UTC,
                             expected_login=invalid)

    def test_non_demo_or_unapproved_server_blocks_before_quote_read(self):
        # A wrong venue mode or server must not even request EURUSD prices.
        class NoQuoteOnUnsafeSession(FakeMT5):
            def symbol_info_tick(self, symbol):
                raise AssertionError("unsafe session must not request a quote")

        for settings in ({"mode": 2}, {"mode": 1}, {"server": "production"},
                         {"connected": False}):
            with self.subTest(settings=settings):
                terminal = NoQuoteOnUnsafeSession(**settings)
                with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                    snapshot(terminal, {"approved-demo"}, clock=lambda: UTC,
                             expected_login=101)
                self.assertEqual(terminal.calls, 1)

    def test_wrong_expected_account_blocks_before_quote_read(self):
        class NoQuoteOnMismatch(FakeMT5):
            def symbol_info_tick(self, symbol):
                self.quote_requested = True
                raise AssertionError("quote must not be read for wrong account")

        terminal = NoQuoteOnMismatch()
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account identity does not match"):
            snapshot(terminal, {"approved-demo"}, clock=lambda: UTC,
                     expected_login=202)
        self.assertFalse(getattr(terminal, "quote_requested", False))
        self.assertEqual(terminal.calls, 1)

    def test_mutable_mt5_account_object_cannot_mask_mid_read_switch(self):
        # Some adapters may reuse/mutate the same account-info object. The
        # second observation must independently match the owner expectation.
        class ReusedAccountMT5(FakeMT5):
            def __init__(self, *, switch_server=False):
                super().__init__()
                self.shared = SimpleNamespace(
                    trade_mode=0, server="approved-demo", login=101)
                self.switch_server = switch_server

            def account_info(self):
                self.calls += 1
                if self.calls == 2:
                    if self.switch_server:
                        self.shared.server = "unapproved-production"
                    else:
                        self.shared.login = 202
                return self.shared

        for switch_server in (False, True):
            with self.subTest(switch_server=switch_server):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch"):
                    snapshot(ReusedAccountMT5(switch_server=switch_server),
                             {"approved-demo"}, clock=lambda: UTC,
                             expected_login=101)

    def test_invalid_identity_on_second_observation_is_blocked(self):
        class DriftMT5(FakeMT5):
            def account_info(self):
                account = super().account_info()
                if self.calls == 2:
                    account.login = None
                return account
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch"):
            snapshot(DriftMT5(), {"approved-demo"}, clock=lambda: UTC)

    def test_malformed_allowlist_never_matches_server_by_substring(self):
        for invalid in ("approved-demo", ["approved-demo"], {}, set(),
                        {""}, {"  "}, {42}, {True}):
            with self.subTest(allowlist=repr(invalid)):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: exact server allowlist"):
                    snapshot(FakeMT5(), invalid, clock=lambda: UTC)

    def test_malformed_server_identity_fails_closed(self):
        for bad in (None, "", "  ", 42, True, [], {}):
            with self.subTest(server=repr(bad)):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                    snapshot(FakeMT5(server=bad), {"approved-demo"}, clock=lambda: UTC)

        class SecondServerDrift(FakeMT5):
            def account_info(self):
                account = super().account_info()
                if self.calls == 2:
                    account.server = []
                return account

        with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
            snapshot(SecondServerDrift(), {"approved-demo"}, clock=lambda: UTC)

    def test_reused_mutable_account_object_server_switch_between_allowed_servers_blocks(self):
        # Both server names are approved, but the session must remain unchanged.
        class ReusedAccountMT5(FakeMT5):
            def __init__(self):
                super().__init__()
                self.shared = SimpleNamespace(login=101, trade_mode=0, server="approved-demo")

            def account_info(self):
                self.calls += 1
                if self.calls == 2:
                    self.shared.server = "other-approved-demo"
                return self.shared

        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch or reconnect"):
            snapshot(ReusedAccountMT5(), {"approved-demo", "other-approved-demo"},
                     clock=lambda: UTC)

    def test_valid_allowlisted_server_switch_during_tick_is_blocked(self):
        # Both server names may be allowed individually, but a session transition
        # during quote collection must never produce a positive evidence snapshot.
        class ServerSwitchMT5(FakeMT5):
            def account_info(self):
                account = super().account_info()
                if self.calls == 2:
                    account.server = "other-approved-demo"
                return account

        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch or reconnect"):
            snapshot(ServerSwitchMT5(), {"approved-demo", "other-approved-demo"},
                     clock=lambda: UTC, expected_login=101)

    def test_missing_identity_or_connection_fields_fail_closed_on_both_reads(self):
        # Incomplete broker responses must never escape as AttributeError or evidence.
        for field in ("login", "server", "connected"):
            for read in (1, 2):
                class MissingFieldMT5(FakeMT5):
                    def __init__(self):
                        super().__init__()
                        self.terminal_reads = 0

                    def account_info(self):
                        account = super().account_info()
                        if field in ("login", "server") and self.calls == read:
                            delattr(account, field)
                        return account

                    def terminal_info(self):
                        self.terminal_reads += 1
                        terminal = super().terminal_info()
                        if field == "connected" and self.terminal_reads == read:
                            delattr(terminal, "connected")
                        return terminal

                with self.subTest(field=field, read=read):
                    with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                        snapshot(MissingFieldMT5(), {"approved-demo"}, clock=lambda: UTC)

    def test_missing_account_mode_field_fails_closed_on_both_reads(self):
        class MissingModeMT5(FakeMT5):
            def __init__(self, missing_read):
                super().__init__()
                self.missing_read = missing_read

            def account_info(self):
                account = super().account_info()
                if self.calls == self.missing_read:
                    del account.trade_mode
                return account

        for missing_read in (1, 2):
            with self.subTest(read=missing_read):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                    snapshot(MissingModeMT5(missing_read), {"approved-demo"},
                             clock=lambda: UTC)

    def test_disconnect_or_account_mode_change_between_reads_blocks(self):
        class DisconnectOnSecondRead(FakeMT5):
            def terminal_info(self):
                self.terminal_reads = getattr(self, "terminal_reads", 0) + 1
                return SimpleNamespace(connected=self.terminal_reads == 1)

        class ModeChangeOnSecondRead(FakeMT5):
            def account_info(self):
                account = super().account_info()
                if self.calls == 2:
                    account.trade_mode = 2
                return account

        for mt5 in (DisconnectOnSecondRead(), ModeChangeOnSecondRead()):
            with self.subTest(case=type(mt5).__name__):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch or reconnect"):
                    snapshot(mt5, {"approved-demo"}, clock=lambda: UTC)

    def test_invalid_initial_clock_blocks_before_quote_request(self):
        class NoQuoteOnBadClock(FakeMT5):
            def symbol_info_tick(self, symbol):
                raise AssertionError("invalid UTC clock must block before quote access")

        for bad_clock in (lambda: dt.datetime(2026, 12, 10, 5, 0),
                          lambda: "not-a-datetime"):
            with self.subTest(clock=repr(bad_clock)):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: local UTC clock invalid"):
                    snapshot(NoQuoteOnBadClock(), {"approved-demo"}, clock=bad_clock,
                             expected_login=101)

    def test_quote_expiring_during_observation_is_blocked(self):
        # The observation remains within its 10-second limit; only the tick
        # expires (299 seconds old at receipt, 301 seconds old at completion).
        times = iter((UTC, UTC + dt.timedelta(seconds=2)))
        expiring_tick = int((UTC - dt.timedelta(seconds=299)).timestamp())
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: stale"):
            snapshot(FakeMT5(tick_time=expiring_tick), {"approved-demo"},
                     clock=lambda: next(times))

    def test_stalled_quote_read_blocks_even_if_tick_is_fresh(self):
        # A newly timestamped quote cannot validate a long, unstable MT5 read.
        times = iter((UTC, UTC + dt.timedelta(seconds=11)))
        fresh_tick = int((UTC + dt.timedelta(seconds=10)).timestamp())
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: MT5 observation window exceeded"):
            snapshot(FakeMT5(tick_time=fresh_tick), {"approved-demo"},
                     clock=lambda: next(times), expected_login=101)

    def test_tick_during_observation_window_is_accepted_without_certifying_origin(self):
        times = iter((UTC, UTC + dt.timedelta(seconds=2)))
        during_call = int((UTC + dt.timedelta(seconds=1)).timestamp())
        item = snapshot(FakeMT5(tick_time=during_call), {"approved-demo"},
                        clock=lambda: next(times))["xchief_mt5_demo"]
        self.assertFalse(item["timestamp_origin_verified"])
        self.assertEqual(item["quote_received_at_utc"], (UTC + dt.timedelta(seconds=2)).isoformat())

    def test_tick_after_completed_observation_is_blocked(self):
        times = iter((UTC, UTC + dt.timedelta(seconds=2)))
        after_call = int((UTC + dt.timedelta(seconds=3)).timestamp())
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: stale, future or inconsistent"):
            snapshot(FakeMT5(tick_time=after_call), {"approved-demo"},
                     clock=lambda: next(times))

    def test_optional_mt5_millisecond_timestamp_must_match_seconds(self):
        class MillisecondMT5(FakeMT5):
            def __init__(self, milliseconds):
                super().__init__()
                self.milliseconds = milliseconds

            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                tick.time_msc = self.milliseconds
                return tick

        # A valid tick must not be later than the recorded receipt instant (UTC).
        valid = 1796878800000
        self.assertEqual(snapshot(MillisecondMT5(valid), {"approved-demo"},
                                  clock=lambda: UTC)["xchief_mt5_demo"]["quote_symbol"], "EURUSD")
        for invalid in (0, -1, True, "1796878800000", 1796878799999,
                        1796878801000, 1796878800):
            with self.subTest(milliseconds=repr(invalid)):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: broker tick millisecond"):
                    snapshot(MillisecondMT5(invalid), {"approved-demo"}, clock=lambda: UTC)

    def test_subsecond_tick_during_call_is_accepted_but_future_tick_blocked(self):
        # Millisecond ticks within the read window are valid; after its end is not.
        class SubsecondMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                tick.time_msc = self.tick_time * 1000 + 500
                return tick

        times = iter((UTC + dt.timedelta(milliseconds=250),
                      UTC + dt.timedelta(milliseconds=750)))
        item = snapshot(SubsecondMT5(), {"approved-demo"},
                        clock=lambda: next(times))["xchief_mt5_demo"]
        self.assertFalse(item["timestamp_origin_verified"])
        times = iter((UTC + dt.timedelta(milliseconds=250),
                      UTC + dt.timedelta(milliseconds=400)))
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: stale, future or inconsistent"):
            snapshot(SubsecondMT5(), {"approved-demo"}, clock=lambda: next(times))

    def test_invalid_final_clock_fails_closed_without_attribute_error(self):
        for final in ("invalid-clock", None, dt.datetime(2026, 12, 10, 5, 0)):
            with self.subTest(final=repr(final)):
                times = iter((UTC, final))
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: observation clock"):
                    snapshot(FakeMT5(), {"approved-demo"},
                             clock=lambda: next(times), expected_login=101)

    def test_clock_rollback_is_blocked(self):
        times = iter((UTC, UTC - dt.timedelta(seconds=1)))
        with self.assertRaisesRegex(RuntimeError, "BLOCKED: observation clock"):
            snapshot(FakeMT5(), {"approved-demo"}, clock=lambda: next(times))

    def test_nonfinite_and_non_numeric_quotes_fail_closed(self):
        # A DEMO identity must never turn malformed EURUSD prices into evidence.
        for value in (float("nan"), float("inf"), -float("inf"), "1.08", None):
            for side in ("bid", "ask"):
                with self.subTest(side=side, value=repr(value)):
                    quote = {"bid": 1.08, "ask": 1.081}
                    quote[side] = value
                    with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                        snapshot(FakeMT5(**quote), {"approved-demo"}, clock=lambda: UTC)

    def test_oversized_numeric_quotes_fail_closed_without_overflow(self):
        # Python math.isfinite can raise OverflowError for enormous integers.
        for side in ("bid", "ask"):
            with self.subTest(side=side):
                quote = {"bid": 1.08, "ask": 1.081}
                quote[side] = 10 ** 10000
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: invalid quote"):
                    snapshot(FakeMT5(**quote), {"approved-demo"}, clock=lambda: UTC)

    def test_missing_bid_or_ask_field_fails_closed(self):
        class MissingSideMT5(FakeMT5):
            def __init__(self, missing_side):
                super().__init__()
                self.missing_side = missing_side

            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                delattr(tick, self.missing_side)
                return tick

        for missing_side in ("bid", "ask"):
            with self.subTest(side=missing_side):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: missing quote"):
                    snapshot(MissingSideMT5(missing_side), {"approved-demo"},
                             clock=lambda: UTC)

    def test_out_of_range_broker_timestamp_fails_closed(self):
        # A malformed MT5 timestamp must not escape as an unhandled platform error.
        for timestamp in (10 ** 30,):
            with self.subTest(timestamp=timestamp):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED: broker tick timestamp out of range"):
                    snapshot(FakeMT5(tick_time=timestamp), {"approved-demo"}, clock=lambda: UTC)

    def test_mutable_account_object_server_switch_between_allowlisted_servers_blocks(self):
        # A reused mutable account object must not hide a server transition,
        # even when both server names are individually approved for DEMO.
        class ReusedAccountMT5(FakeMT5):
            def __init__(self):
                super().__init__()
                self.shared = SimpleNamespace(trade_mode=0, server="approved-demo", login=101)

            def account_info(self):
                return self.shared

            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                self.shared.server = "second-approved-demo"
                return tick

        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch or reconnect"):
            snapshot(ReusedAccountMT5(), {"approved-demo", "second-approved-demo"},
                     clock=lambda: UTC)

    def test_mutable_account_object_login_switch_fails_closed(self):
        # Some MT5 adapters reuse the same mutable object across reads.
        class ReusedAccountMT5(FakeMT5):
            def __init__(self):
                super().__init__()
                self.shared = SimpleNamespace(trade_mode=0, server="approved-demo", login=101)

            def account_info(self):
                return self.shared

            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                self.shared.login = 202
                return tick

        with self.assertRaisesRegex(RuntimeError, "BLOCKED: account switch"):
            snapshot(ReusedAccountMT5(), {"approved-demo"}, clock=lambda: UTC)

    def test_fail_closed_cases(self):
        cases = [
            (FakeMT5(mode=2), {"approved-demo"}),
            (FakeMT5(login=None), {"approved-demo"}),
            (FakeMT5(login="101"), {"approved-demo"}),
            (FakeMT5(login=True), {"approved-demo"}),
            (FakeMT5(login=0), {"approved-demo"}),
            (FakeMT5(login=-1), {"approved-demo"}),
            (FakeMT5(connected=False), {"approved-demo"}),
            (FakeMT5(connected="yes"), {"approved-demo"}),
            (FakeMT5(connected=1), {"approved-demo"}),
            (FakeMT5(server="production"), {"approved-demo"}),
            (FakeMT5(switch=True), {"approved-demo"}),
            (FakeMT5(bid=0), {"approved-demo"}),
            (FakeMT5(bid=1.09, ask=1.08), {"approved-demo"}),
            (FakeMT5(bid=True), {"approved-demo"}),
            (FakeMT5(ask=False), {"approved-demo"}),
        ]
        cases.extend([
            (FakeMT5(tick_time=None), {"approved-demo"}),
            (FakeMT5(tick_time=1796878400), {"approved-demo"}),
            (FakeMT5(tick_time=1796878900), {"approved-demo"}),
        ])
        for mt5, allowlist in cases:
            with self.subTest(case=mt5.__dict__):
                with self.assertRaisesRegex(RuntimeError, "BLOCKED"):
                    snapshot(mt5, allowlist, clock=lambda: UTC)


    def test_broker_millisecond_timestamp_must_match_epoch_seconds(self):
        class MillisecondMT5(FakeMT5):
            def __init__(self, time_msc):
                super().__init__(tick_time=1796878800)
                self.time_msc = time_msc

            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                tick.time_msc = self.time_msc
                return tick

        # Exact millisecond/second agreement is accepted as a read-only snapshot.
        accepted = MillisecondMT5(1796878800123)
        item = snapshot(
            accepted, {"approved-demo"},
            clock=lambda: dt.datetime.fromtimestamp(
                1796878800.5, tz=dt.timezone.utc),
        )["xchief_mt5_demo"]
        self.assertEqual(item["broker_tick_at_utc"],
                         "2026-12-10T05:00:00.123000+00:00")

        # A millisecond timestamp from a different second must never be
        # silently truncated to the integer-second timestamp.
        rejected = MillisecondMT5(1796878801123)
        with self.assertRaisesRegex(
                RuntimeError,
                "BLOCKED: broker tick millisecond timestamp inconsistent"):
            snapshot(
                rejected, {"approved-demo"},
                clock=lambda: dt.datetime.fromtimestamp(
                    1796878800.5, tz=dt.timezone.utc),
            )


if __name__ == "__main__":
    unittest.main()
