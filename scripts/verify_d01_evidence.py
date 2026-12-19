"""D01 offline evidence gate: inspect sanitized owner observations, never connect to venues.

Usage: python scripts/verify_d01_evidence.py evidence.json [--venue xchief_mt5_demo|toobit]
Exit 0 means evidence is complete for *review*, not trading authorization.
"""
import argparse
import datetime as dt
import json
import math
import sys

VENUES = ("xchief_mt5_demo", "toobit")
REQUIRED = ("observed_at_utc", "market_data_read_only", "timestamp_origin_verified",
            "credential_scope_verified", "evidence_reference")


def finite_positive_price(value):
    """Reject bool, non-finite floats and oversized JSON integers without raising."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value) and value > 0
    except (OverflowError, ValueError, TypeError):
        return False


def verify(record, *, now_utc=None, max_age=dt.timedelta(hours=24), venue=None):
    """Reject stale/future observations; caller may inject a deterministic UTC clock."""
    now = now_utc if now_utc is not None else dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None or now.utcoffset() != dt.timedelta(0):
        raise ValueError("now_utc must be timezone-aware UTC")
    if venue is not None and venue not in VENUES:
        raise ValueError("unknown venue")
    errors = []
    if not isinstance(record, dict):
        return ["root must be an object"]
    for current_venue in ((venue,) if venue is not None else VENUES):
        item = record.get(current_venue)
        venue_name = current_venue
        if not isinstance(item, dict):
            errors.append(f"{venue_name}: missing observation")
            continue
        for key in REQUIRED:
            if key not in item:
                errors.append(f"{venue_name}: missing {key}")
        for key in ("market_data_read_only", "timestamp_origin_verified",
                    "credential_scope_verified"):
            if item.get(key) is not True:
                errors.append(f"{venue_name}: {key} not independently evidenced")
        if current_venue == "xchief_mt5_demo":
            # Account mode must come from the owner-local MT5 read-only observation.
            # A server name or generic demo label is not sufficient evidence.
            if item.get("observation_source") != "owner_local_mt5_read_only":
                errors.append(f"{venue_name}: owner-local MT5 read-only observation provenance missing")
            if item.get("account_trade_mode") != "ACCOUNT_TRADE_MODE_DEMO":
                errors.append(f"{venue_name}: verified MT5 DEMO account mode missing or mismatched")
        tick_time = None
        if current_venue == "xchief_mt5_demo":
            # These claims must originate from the owner-local read-only terminal
            # preflight. This gate does not itself connect to MT5.
            for field in ("terminal_connected", "server_allowlist_verified",
                          "session_identity_stable", "account_identity_matches_expected",
                          "quote_session_matches_account_observation",
                          "emergency_stop_disengaged"):
                if item.get(field) is not True:
                    errors.append(f"{venue_name}: {field} not evidenced")
            if item.get("quote_symbol") != "EURUSD":
                errors.append(f"{venue_name}: EURUSD quote identity not evidenced")
            # A timestamp without an actual finite, positive bid/ask is not a quote.
            # Reject booleans and numeric strings; never infer or synthesize prices.
            bid, ask = item.get("quote_bid"), item.get("quote_ask")
            if (type(bid) not in (int, float) or type(ask) not in (int, float)
                    or not finite_positive_price(bid) or not finite_positive_price(ask)
                    or bid <= 0 or ask <= 0 or bid > ask):
                errors.append(f"{venue_name}: invalid EURUSD bid/ask quote")
            # A newly received quote may carry an old broker tick: validate both clocks.
            broker_stamp = item.get("broker_tick_at_utc")
            try:
                broker_time = dt.datetime.fromisoformat(broker_stamp.replace("Z", "+00:00"))
                if broker_time.tzinfo is None or broker_time.utcoffset() != dt.timedelta(0):
                    raise ValueError("not UTC")
                broker_age = now - broker_time
                if broker_age < dt.timedelta(0) or broker_age > dt.timedelta(minutes=5):
                    errors.append(f"{venue_name}: broker EURUSD tick stale or future")
            except (AttributeError, TypeError, ValueError):
                broker_time = None
                errors.append(f"{venue_name}: invalid broker EURUSD tick UTC timestamp")
            tick = item.get("quote_received_at_utc")
            try:
                tick_time = dt.datetime.fromisoformat(tick.replace("Z", "+00:00"))
                if tick_time.tzinfo is None or tick_time.utcoffset() != dt.timedelta(0):
                    raise ValueError("not UTC")
                tick_age = now - tick_time
                if tick_age < dt.timedelta(0) or tick_age > dt.timedelta(minutes=5):
                    errors.append(f"{venue_name}: EURUSD quote stale or future")
            except (AttributeError, TypeError, ValueError):
                tick_time = None  # Invalid timestamps must never reach aware/naive comparisons.
                errors.append(f"{venue_name}: invalid EURUSD quote UTC timestamp")
        stamp = item.get("observed_at_utc")
        try:
            parsed = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
                raise ValueError("not UTC")
            if current_venue == "xchief_mt5_demo" and broker_time is not None and tick_time is not None and broker_time > tick_time:
                errors.append(f"{venue_name}: broker tick postdates quote receipt")
            if current_venue == "xchief_mt5_demo" and tick_time is not None and tick_time < parsed:
                # Collector timestamps the account observation before the quote read.
                # Completion must not predate that initial observation.
                errors.append(f"{venue_name}: quote receipt predates account observation")
            age = now - parsed
            # MT5 account/connection identity must be observed near the quote, not merely within the general 24h evidence window.
            effective_max_age = min(max_age, dt.timedelta(minutes=5)) if current_venue == "xchief_mt5_demo" else max_age
            if age < dt.timedelta(0) or age > effective_max_age:
                errors.append(f"{venue_name}: stale or future observation")
        except (AttributeError, TypeError, ValueError):
            errors.append(f"{venue_name}: invalid UTC observation timestamp")
        ref = item.get("evidence_reference")
        if not isinstance(ref, str) or not ref.strip():
            errors.append(f"{venue_name}: missing sanitized evidence reference")
    sandbox = record.get("toobit_sandbox") if venue in (None, "toobit") else None
    # Public quotes, account access and a named sandbox cannot establish demo-only routing.
    # Require separately asserted read-only virtual mode AND official demo routing proof;
    # these claims remain review inputs, never order authorization.
    if venue in (None, "toobit") and (not isinstance(sandbox, dict) or sandbox.get("account_access_verified") is not True
            or sandbox.get("virtual_account_mode_read_only_verified") is not True
            or sandbox.get("demo_only_routing_officially_verified") is not True
            or not isinstance(sandbox.get("official_evidence_reference"), str)
            or not sandbox["official_evidence_reference"].strip()):
        errors.append("Toobit demo-only virtual mode/routing unverified: use local paper only")
    return errors


def reject_duplicate_keys(pairs):
    """Fail closed: duplicate JSON keys could overwrite account mode or read-only flags."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON evidence key")
        result[key] = value
    return result


def reject_nonstandard_constant(value):
    """JSON NaN/Infinity are nonstandard and cannot be trusted as evidence."""
    raise ValueError("nonstandard JSON evidence number")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline D01 evidence review; never order authorization")
    parser.add_argument("path", help="local sanitized JSON evidence file")
    parser.add_argument("--venue", choices=VENUES, default=None,
                        help="review a venue independently; default requires both")
    args = parser.parse_args(argv)
    with open(args.path, encoding="utf-8") as stream:
        try:
            record = json.load(stream, object_pairs_hook=reject_duplicate_keys,
                               parse_constant=reject_nonstandard_constant)
        except (ValueError, json.JSONDecodeError):
            print("BLOCKED: malformed or ambiguous JSON evidence")
            return 1
    errors = verify(record, venue=args.venue)
    for error in errors:
        print("BLOCKED:", error)
    if errors:
        return 1
    print("EVIDENCE_READY_FOR_INDEPENDENT_REVIEW; NOT ORDER AUTHORIZATION")
    return 0


if __name__ == "__main__":
    sys.exit(main())
