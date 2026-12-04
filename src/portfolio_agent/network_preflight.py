"""Execution advice for signed-in Codex, not an account billing control."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def evaluate(snapshot, policy, now=None):
    """Check execution and account settings; usage observations are not required.

    ``now`` remains accepted for callers of the previous usage-gated evaluator.
    """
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
