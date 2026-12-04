import json
import math
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from portfolio_agent.network_preflight import evaluate, main

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT / ".agents/portfolio-network.json").read_bytes())
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


@pytest.fixture
def snapshot():
    # Synthetic observations only: never a claim to have verified a cloud task.
    return {
        "auth_mode": "chatgpt",
        "automatic_reload": "off",
        "environment_runnable": True,
        "delegation_available": True,
        "branch": "develop",
        "active_specialists": 0,
        "ordinary_usage_allowed": True,
        "observed_at": NOW.isoformat(),
        "primary_used_percent": 30,
        "secondary_used_percent": 10,
        "credit_balance": "0",
        "has_credits": False,
    }


def test_positive_preflight_is_one_stage_advice_not_billing_guarantee(snapshot):
    result = evaluate(snapshot, POLICY, NOW)
    assert result["decision"] == "allow_one_stage"
    assert result["reasons"] == []
    assert not result["billing_cap"] and not result["launches_agents"]
    assert result["account_settings_required"]


@pytest.mark.parametrize(
    "changes",
    [
        {"auth_mode": "api_key"},
        {"automatic_reload": "on"},
        {"automatic_reload": None},
        {"credit_balance": "5", "has_credits": True},
        {"credit_balance": "-1"},
        {"credit_balance": None},
        {"credit_balance": "NaN"},
        {"has_credits": None},
        {"primary_used_percent": 80},
        {"secondary_used_percent": 80},
        {"primary_used_percent": math.nan},
        {"secondary_used_percent": None},
        {"ordinary_usage_allowed": False},
        {"active_specialists": 1},
        {"active_specialists": None},
        {"branch": "main"},
        {"environment_runnable": False},
        {"delegation_available": None},
        {"observed_at": None},
        {"observed_at": "not-a-time"},
        {"observed_at": (NOW - timedelta(seconds=121)).isoformat()},
        {"observed_at": (NOW + timedelta(seconds=1)).isoformat()},
    ],
)
def test_unknown_low_allowance_or_credit_exposure_stops_scheduling(snapshot, changes):
    snapshot.update(changes)
    result = evaluate(snapshot, POLICY, NOW)
    assert result["decision"] == "wait" and result["reasons"]


def test_omitted_usage_is_not_treated_as_zero(snapshot):
    del snapshot["primary_used_percent"]
    assert evaluate(snapshot, POLICY, NOW)["decision"] == "wait"


def test_cli_only_evaluates_local_observations_and_cannot_launch(tmp_path, snapshot, capsys):
    snapshot["observed_at"] = datetime.now(UTC).isoformat()
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot))
    assert main([str(path), "--policy", str(ROOT / ".agents/portfolio-network.json")]) == 0
    assert json.loads(capsys.readouterr().out)["launches_agents"] is False
    snapshot["has_credits"] = True
    path.write_text(json.dumps(snapshot))
    assert main([str(path), "--policy", str(ROOT / ".agents/portfolio-network.json")]) == 2


def test_role_definitions_match_the_network_and_inherit_one_parent_model():
    names = {role["name"] for role in POLICY["roles"]}
    assert len(names) == len(POLICY["roles"]) == 10
    files = list((ROOT / ".codex/agents").glob("*.toml"))
    agents = [tomllib.loads(path.read_text(encoding="utf-8")) for path in files]
    assert {agent["name"] for agent in agents} == names
    for agent in agents:
        assert agent["description"] and agent["developer_instructions"]
        assert "model" not in agent and "model_provider" not in agent
    for role in POLICY["roles"]:
        assert set(role["next"]) <= names
    local = tomllib.loads((ROOT / ".codex/config.toml").read_text())
    assert local["agents"]["max_concurrent_threads_per_session"] == 1
    assert POLICY["limits"]["recursive_delegation"] is False
    assert POLICY["billing"]["api_keys_allowed"] is False
    assert POLICY["automatic_dispatch_enabled"] is False
    assert POLICY["cloud_preflight_verified"] is False
