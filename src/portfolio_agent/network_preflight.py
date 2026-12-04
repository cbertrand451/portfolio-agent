"""Conservative scheduling advice for signed-in Codex, not an account billing control."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


def evaluate(snapshot, policy, now=None):
    """Reject unknown/stale evidence. The caller must obtain fresh, real host-tool data."""
    now = now or datetime.now(UTC)
    reasons = []
    if snapshot.get("auth_mode") != "chatgpt":
        reasons.append("signed_in_auth_not_verified")
    if snapshot.get("automatic_reload") != "off":
        reasons.append("automatic_reload_off_not_confirmed")
    if snapshot.get("environment_runnable") is not True:
        reasons.append("cloud_environment_not_ready")
    if snapshot.get("delegation_available") is not True:
        reasons.append("cloud_delegation_not_verified")
    if snapshot.get("branch") != policy["integration_branch"]:
        reasons.append("wrong_source_branch")
    if snapshot.get("active_specialists") != 0:
        reasons.append("specialist_already_active_or_unknown")
    if snapshot.get("ordinary_usage_allowed") is not True:
        reasons.append("included_usage_not_available")
    try:
        if not isinstance(snapshot.get("observed_at"), str):
            raise ValueError("missing observation time")
        observed = datetime.fromisoformat(snapshot["observed_at"].replace("Z", "+00:00"))
        age = (now - observed).total_seconds()
        if age < 0 or age > policy["billing"]["snapshot_max_age_seconds"]:
            reasons.append("usage_snapshot_stale")
    except (KeyError, ValueError, TypeError):
        reasons.append("usage_snapshot_time_unknown")
    for key in ("primary_used_percent", "secondary_used_percent"):
        used = snapshot.get(key)
        if type(used) not in (int, float) or not 0 <= used <= 100:
            reasons.append(key + "_unknown")
        elif used >= policy["billing"]["stop_before_used_percent"]:
            reasons.append(key + "_reserve_reached")
    try:
        balance = Decimal(str(snapshot["credit_balance"]))
        if not balance.is_finite() or balance != 0 or snapshot.get("has_credits") is not False:
            reasons.append("credit_fallback_not_excluded")
    except (KeyError, ValueError, InvalidOperation):
        reasons.append("credit_balance_unknown")
    return {
        "decision": "wait" if reasons else "allow_one_stage",
        "reasons": reasons,
        "billing_cap": False,
        "account_settings_required": True,
        "snapshot_is_not_authentication_attestation": True,
        "launches_agents": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--policy", type=Path, default=Path(".agents/portfolio-network.json"))
    args = parser.parse_args(argv)
    if args.snapshot.stat().st_size > 16384 or args.policy.stat().st_size > 32768:
        parser.error("preflight input too large")
    decision = evaluate(
        json.loads(args.snapshot.read_bytes()), json.loads(args.policy.read_bytes())
    )
    print(json.dumps(decision, indent=2))
    return 0 if decision["decision"] == "allow_one_stage" else 2


if __name__ == "__main__":
    raise SystemExit(main())
