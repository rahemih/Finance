"""Owner-local, read-only MT5 snapshot. Never logs in, sends orders or prints account IDs.

Run on the owner's Windows PC with an already-open, owner-authorized DEMO MT5
terminal: python scripts/d01_mt5_local_snapshot.py --server-allowlist-file PATH --expected-login-file PATH
Requires the locally installed MetaTrader5 Python package. Output is a
sanitized review INPUT, not evidence of broker certification or order approval.
Keep the allowlist file private; it contains exact permitted server names.
"""
import argparse
import datetime as dt
import json
from pathlib import Path


def snapshot(mt5, allowed_servers, *, clock=None, expected_login=None):
    """Fail closed on mode, identity drift, disconnect or missing EURUSD tick."""
    if (type(allowed_servers) not in (set, frozenset) or not allowed_servers
            or any(type(server) is not str or not server.strip()
                   for server in allowed_servers)):
        raise RuntimeError("BLOCKED: exact server allowlist invalid")
    if type(expected_login) is not int or expected_login <= 0:
        raise RuntimeError("BLOCKED: expected account identity invalid")
    now = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    try:
        first = mt5.account_info()
        terminal = mt5.terminal_info()
    except Exception:
        raise RuntimeError("BLOCKED: account/terminal observation failed") from None
    if first is None or terminal is None:
        raise RuntimeError("BLOCKED: account/terminal observation unavailable")
    if type(getattr(first, "login", None)) is not int or first.login <= 0:
        raise RuntimeError("BLOCKED: account identity unavailable")
    if first.login != expected_login:
        raise RuntimeError("BLOCKED: account identity does not match owner-local expectation")
    if type(getattr(first, "trade_mode", None)) is not int or first.trade_mode != 0:
        raise RuntimeError("BLOCKED: account is not MT5 DEMO")
    if (type(getattr(terminal, "connected", None)) is not bool or not terminal.connected
            or type(getattr(first, "server", None)) is not str or not first.server.strip()
            or first.server not in allowed_servers):
        raise RuntimeError("BLOCKED: disconnected or server not allowlisted")
    # Freeze initial server: MT5 wrappers may reuse a mutable account object.
    initial_server = first.server
    initial_login = first.login
    received = now()
    if (not isinstance(received, dt.datetime) or received.tzinfo is None
            or received.utcoffset() != dt.timedelta(0)):
        raise RuntimeError("BLOCKED: local UTC clock invalid")
    try:
        tick = mt5.symbol_info_tick("EURUSD")
        second = mt5.account_info()
        terminal_after = mt5.terminal_info()
    except Exception:
        raise RuntimeError("BLOCKED: quote/session observation failed") from None
    if tick is None or second is None or terminal_after is None:
        raise RuntimeError("BLOCKED: quote/session observation unavailable")
    if (type(getattr(second, "login", None)) is not int or second.login <= 0
            or initial_login != second.login or second.login != expected_login
            or type(getattr(second, "server", None)) is not str
            or not second.server.strip() or initial_server != second.server
            or second.server not in allowed_servers
            or type(getattr(second, "trade_mode", None)) is not int or second.trade_mode != 0
            or type(getattr(terminal_after, "connected", None)) is not bool or not terminal_after.connected):
        raise RuntimeError("BLOCKED: account switch or reconnect during observation")
    bid = getattr(tick, "bid", None)
    ask = getattr(tick, "ask", None)
    if type(bid) not in (int, float) or type(ask) not in (int, float):
        raise RuntimeError("BLOCKED: missing quote")
    import math
    try:
        valid_quote = math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask
    except (OverflowError, ValueError, TypeError):
        valid_quote = False
    if not valid_quote:
        raise RuntimeError("BLOCKED: invalid quote")
    if received.tzinfo is None or received.utcoffset() != dt.timedelta(0):
        raise RuntimeError("BLOCKED: local UTC clock invalid")
    tick_epoch = getattr(tick, "time", None)
    if type(tick_epoch) is not int or tick_epoch <= 0:
        raise RuntimeError("BLOCKED: broker tick timestamp absent")
    tick_msc = getattr(tick, "time_msc", None)
    if tick_msc is not None and (type(tick_msc) is not int or tick_msc <= 0
                                 or tick_msc // 1000 != tick_epoch):
        raise RuntimeError("BLOCKED: broker tick millisecond timestamp inconsistent")
    # Prefer the broker's millisecond precision when available. Comparing only
    # integer seconds can wrongly accept a tick later than quote receipt.
    try:
        tick_utc = dt.datetime.fromtimestamp(
            tick_msc / 1000 if tick_msc is not None else tick_epoch,
            tz=dt.timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise RuntimeError("BLOCKED: broker tick timestamp out of range") from None
    completed = now()
    if (not isinstance(completed, dt.datetime) or completed.tzinfo is None
            or completed.utcoffset() != dt.timedelta(0) or completed < received):
        raise RuntimeError("BLOCKED: observation clock moved backwards or lost UTC")
    # Quote freshness alone cannot validate a stalled session observation.
    if (completed - received).total_seconds() > 10:
        raise RuntimeError("BLOCKED: MT5 observation window exceeded")
    age_seconds = (completed - tick_utc).total_seconds()
    if not 0 <= age_seconds <= 300 or tick_utc > completed:
        # Tick time must not exceed the end of the observation window.
        # Ticks created during the MT5 call are valid; source-time trust remains unverified.
        raise RuntimeError("BLOCKED: stale, future or inconsistent broker tick")
    return {"xchief_mt5_demo": {
        "observed_at_utc": received.isoformat(),
        "quote_received_at_utc": completed.isoformat(),
        "broker_tick_at_utc": tick_utc.isoformat(),
        "observation_source": "owner_local_mt5_read_only",
        "account_trade_mode": "ACCOUNT_TRADE_MODE_DEMO",
        "terminal_connected": True,
        "server_allowlist_verified": True,
        "session_identity_stable": True,
        "account_identity_matches_expected": True,
        "quote_session_matches_account_observation": True,
        "emergency_stop_disengaged": False,
        "quote_symbol": "EURUSD",
        "quote_bid": bid, "quote_ask": ask,
        "market_data_read_only": True,
        "timestamp_origin_verified": False,
        "credential_scope_verified": False,
        "evidence_reference": "OWNER_LOCAL_UNREVIEWED"
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-allowlist-file", required=True)
    parser.add_argument("--expected-login-file", required=True, help="private local file containing the expected numeric account ID")
    args = parser.parse_args()
    try:
        allowed = {line.strip() for line in Path(args.server_allowlist_file).read_text(
            encoding="utf-8").splitlines() if line.strip()}
    except (OSError, UnicodeError):
        parser.error("private server allowlist unavailable or unreadable")
    if not allowed:
        parser.error("nonempty private server allowlist required")
    expected_login = None
    if args.expected_login_file:
        try:
            raw = Path(args.expected_login_file).read_text(encoding="utf-8").strip()
            if not raw.isascii() or not raw.isdecimal() or int(raw) <= 0:
                raise ValueError("invalid account identity")
            expected_login = int(raw)
        except (OSError, ValueError):
            parser.error("private expected account file unavailable or invalid")
    try:
        import MetaTrader5 as mt5
    except ImportError:
        parser.error("MetaTrader5 must be installed locally on Windows")
    try:
        initialized = mt5.initialize()
    except Exception:
        parser.error("authorized MT5 terminal initialization failed; no login attempted")
    if not initialized:
        parser.error("authorized MT5 terminal unavailable; no login attempted")
    try:
        result = snapshot(mt5, allowed, expected_login=expected_login)
    except RuntimeError as exc:
        parser.error(str(exc))
    finally:
        try:
            mt5.shutdown()
        except Exception:
            parser.error("authorized MT5 terminal shutdown failed")
    # Publish evidence only after the local terminal has shut down cleanly.
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
