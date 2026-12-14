"""D01 owner-local CLI happy-path contract, entirely synthetic and offline."""
import contextlib
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import d01_mt5_local_snapshot as collector
from scripts.verify_d01_evidence import verify


class SyntheticTerminal:
    def __init__(self):
        self.initialized = False
        self.shutdown_called = False
        self.account_reads = 0

    def initialize(self):
        self.initialized = True
        return True

    def shutdown(self):
        self.shutdown_called = True

    def account_info(self):
        self.account_reads += 1
        return SimpleNamespace(login=918273, trade_mode=0, server="approved-demo")

    def terminal_info(self):
        return SimpleNamespace(connected=True)

    def symbol_info_tick(self, symbol):
        if symbol != "EURUSD":
            raise AssertionError("unexpected symbol")
        return SimpleNamespace(
            bid=1.0800, ask=1.0802,
            time=int(dt.datetime.now(dt.timezone.utc).timestamp())
        )


class LocalCliEvidenceTests(unittest.TestCase):
    def test_owner_local_cli_emits_sanitized_read_only_evidence(self):
        fake = SyntheticTerminal()
        with tempfile.TemporaryDirectory() as folder:
            allowlist = Path(folder) / "allowlist.txt"
            identity = Path(folder) / "identity.txt"
            allowlist.write_text("approved-demo\n", encoding="utf-8")
            identity.write_text("918273\n", encoding="utf-8")
            args = ["d01_mt5_local_snapshot.py",
                    "--server-allowlist-file", str(allowlist),
                    "--expected-login-file", str(identity)]
            stdout = io.StringIO()
            with patch.object(sys, "argv", args), \
                 patch.dict(sys.modules, {"MetaTrader5": fake}), \
                 contextlib.redirect_stdout(stdout):
                collector.main()
        self.assertTrue(fake.initialized)
        self.assertTrue(fake.shutdown_called)
        self.assertEqual(fake.account_reads, 2)
        raw = stdout.getvalue()
        self.assertNotIn("918273", raw)
        self.assertNotIn("approved-demo", raw)
        self.assertNotIn("identity.txt", raw)
        item = json.loads(raw)["xchief_mt5_demo"]
        self.assertEqual(item["account_trade_mode"], "ACCOUNT_TRADE_MODE_DEMO")
        self.assertTrue(item["account_identity_matches_expected"])
        self.assertTrue(item["session_identity_stable"])
        self.assertEqual(item["quote_symbol"], "EURUSD")
        self.assertTrue(item["terminal_connected"])
        self.assertIn("+00:00", item["broker_tick_at_utc"])
        self.assertFalse(item["credential_scope_verified"])
        self.assertFalse(item["timestamp_origin_verified"])
        self.assertFalse(item["emergency_stop_disengaged"])
        self.assertEqual(item["evidence_reference"], "OWNER_LOCAL_UNREVIEWED")
        errors = verify(json.loads(raw), venue="xchief_mt5_demo")
        for field in ("credential_scope_verified", "timestamp_origin_verified",
                      "emergency_stop_disengaged"):
            self.assertTrue(any(field in error for error in errors), field)
        self.assertTrue(errors)


    def test_owner_local_cli_account_switch_fails_closed_without_evidence(self):
        class SwitchedTerminal(SyntheticTerminal):
            def account_info(self):
                observed = super().account_info()
                if self.account_reads == 2:
                    observed.login = 918274
                return observed

        fake = SwitchedTerminal()
        with tempfile.TemporaryDirectory() as folder:
            allowlist = Path(folder) / "allowlist.txt"
            identity = Path(folder) / "identity.txt"
            allowlist.write_text("approved-demo\n", encoding="utf-8")
            identity.write_text("918273\n", encoding="utf-8")
            args = ["d01_mt5_local_snapshot.py",
                    "--server-allowlist-file", str(allowlist),
                    "--expected-login-file", str(identity)]
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", args), \
                 patch.dict(sys.modules, {"MetaTrader5": fake}), \
                 contextlib.redirect_stdout(stdout), \
                 contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    collector.main()
        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(fake.shutdown_called)
        self.assertEqual(fake.account_reads, 2)
        self.assertIn("BLOCKED: account switch", stderr.getvalue())
        for secret in ("918273", "918274", "approved-demo", "identity.txt"):
            self.assertNotIn(secret, stderr.getvalue())


    def test_owner_local_cli_reconnect_fails_closed_without_evidence(self):
        class ReconnectedTerminal(SyntheticTerminal):
            def __init__(self):
                super().__init__()
                self.terminal_reads = 0

            def terminal_info(self):
                self.terminal_reads += 1
                return SimpleNamespace(connected=self.terminal_reads == 1)

        fake = ReconnectedTerminal()
        with tempfile.TemporaryDirectory() as folder:
            allowlist = Path(folder) / "allowlist.txt"
            identity = Path(folder) / "identity.txt"
            allowlist.write_text("approved-demo\n", encoding="utf-8")
            identity.write_text("918273\n", encoding="utf-8")
            args = ["d01_mt5_local_snapshot.py",
                    "--server-allowlist-file", str(allowlist),
                    "--expected-login-file", str(identity)]
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", args), \
                 patch.dict(sys.modules, {"MetaTrader5": fake}), \
                 contextlib.redirect_stdout(stdout), \
                 contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    collector.main()
        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(fake.shutdown_called)
        self.assertEqual(fake.terminal_reads, 2)
        self.assertIn("BLOCKED: account switch or reconnect", stderr.getvalue())
        for secret in ("918273", "approved-demo", "identity.txt"):
            self.assertNotIn(secret, stderr.getvalue())


    def test_owner_local_cli_stale_eurusd_tick_fails_closed(self):
        class StaleTerminal(SyntheticTerminal):
            def symbol_info_tick(self, symbol):
                tick = super().symbol_info_tick(symbol)
                tick.time -= 601
                return tick

        fake = StaleTerminal()
        with tempfile.TemporaryDirectory() as folder:
            allowlist = Path(folder) / "allowlist.txt"
            identity = Path(folder) / "identity.txt"
            allowlist.write_text("approved-demo\n", encoding="utf-8")
            identity.write_text("918273\n", encoding="utf-8")
            args = ["d01_mt5_local_snapshot.py",
                    "--server-allowlist-file", str(allowlist),
                    "--expected-login-file", str(identity)]
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", args), \
                 patch.dict(sys.modules, {"MetaTrader5": fake}), \
                 contextlib.redirect_stdout(stdout), \
                 contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    collector.main()
        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(fake.shutdown_called)
        self.assertIn("BLOCKED: stale, future or inconsistent broker tick", stderr.getvalue())
        for secret in ("918273", "approved-demo", "identity.txt"):
            self.assertNotIn(secret, stderr.getvalue())


    def test_shutdown_exception_blocks_evidence_and_redacts_private_details(self):
        class ShutdownFailure(SyntheticTerminal):
            def shutdown(self):
                self.shutdown_called = True
                raise RuntimeError("private 918273 approved-demo")

        fake = ShutdownFailure()
        with tempfile.TemporaryDirectory() as folder:
            allowlist = Path(folder) / "allowlist.txt"
            identity = Path(folder) / "identity.txt"
            allowlist.write_text("approved-demo\n", encoding="utf-8")
            identity.write_text("918273\n", encoding="utf-8")
            args = ["d01_mt5_local_snapshot.py",
                    "--server-allowlist-file", str(allowlist),
                    "--expected-login-file", str(identity)]
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", args), \
                 patch.dict(sys.modules, {"MetaTrader5": fake}), \
                 contextlib.redirect_stdout(stdout), \
                 contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    collector.main()
        self.assertNotEqual(raised.exception.code, 0)
        self.assertTrue(fake.shutdown_called)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("terminal shutdown failed", stderr.getvalue())
        for secret in ("918273", "approved-demo", "identity.txt"):
            self.assertNotIn(secret, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
