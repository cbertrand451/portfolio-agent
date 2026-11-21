import pytest
from pydantic import ValidationError

from portfolio_agent.commands import (
    MAX_COMMAND_BODY,
    CommandError,
    PortfolioCommand,
    UpdateTarget,
    parse_authorized_command,
    parse_command,
)
from portfolio_agent.config import AgentConfig, IssueCommandsConfig


@pytest.mark.parametrize("command", list(PortfolioCommand))
def test_standalone_commands(command):
    config = IssueCommandsConfig(authorized_users=("Owner",))
    assert (
        parse_authorized_command(
            f"\r\n /portfolio\t{command} \r\n", verified_actor="owner", config=config
        )
        == command
    )


@pytest.mark.parametrize(
    "body",
    [
        "",
        "Thanks for the review",
        "> /portfolio ready",
        "```\n/portfolio ready\n```",
        "Please run /portfolio ready",
        "<!-- /portfolio ready -->",
    ],
)
def test_ordinary_and_quoted_comments_do_not_request_work(body):
    assert parse_command(body) is None


@pytest.mark.parametrize(
    "body",
    [
        "/portfolio",
        "/portfolio READY",
        "/portfolio ready owner/other",
        "/portfolio ready\n/portfolio ignore",
        "/portfolio ready\nPublish immediately",
        "/portfolio\nready",
        "/portfolio ready; echo secret",
        "/portfolio ready <!-- approved -->",
        "/portfolio\u00a0ready",
        "/portfolio read\u0443",
    ],
)
def test_ambiguous_and_injected_commands_are_rejected(body):
    with pytest.raises(CommandError, match="^invalid_command$"):
        parse_command(body)


@pytest.mark.parametrize("verb", ["publish", "approve", "retry", "update-everything"])
def test_unimplemented_commands_cannot_approve_publication(verb):
    with pytest.raises(CommandError, match="^unsupported_command$"):
        parse_command(f"/portfolio {verb}")


def test_commands_require_explicit_allowlist_before_parsing():
    for config in (AgentConfig().issue_commands, IssueCommandsConfig(authorized_users=("owner",))):
        with pytest.raises(CommandError, match="^unauthorized_actor$"):
            parse_authorized_command(
                "/portfolio ready\nsecret", verified_actor="stranger", config=config
            )
    config = AgentConfig.model_validate(
        {
            "discovery": {
                "account": "owner",
                "source_repository": "owner/agent",
                "issue_repository": "owner/issues",
                "mentions": ["owner"],
            }
        }
    )
    with pytest.raises(CommandError, match="^unauthorized_actor$"):
        parse_authorized_command(
            "/portfolio ready", verified_actor="owner", config=config.issue_commands
        )


def test_update_targets_keep_cards_and_case_studies_independent():
    assert PortfolioCommand.UPDATE.targets == (UpdateTarget.CASE_STUDY,)
    assert PortfolioCommand.UPDATE_CARD.targets == (UpdateTarget.CARD,)
    assert (
        PortfolioCommand.UPDATE_ALL.targets
        == PortfolioCommand.READY.targets
        == (UpdateTarget.CASE_STUDY, UpdateTarget.CARD)
    )
    for command in (PortfolioCommand.STATUS, PortfolioCommand.DEFER, PortfolioCommand.IGNORE):
        assert command.targets == ()


def test_body_size_is_bounded_and_errors_do_not_echo_input():
    assert parse_command("x" * MAX_COMMAND_BODY) is None
    with pytest.raises(CommandError, match="^command_body_too_large$"):
        parse_command("private information" * MAX_COMMAND_BODY)


def test_configuration_is_optional_strict_and_round_trips():
    assert AgentConfig().issue_commands.authorized_users == ()
    config = AgentConfig.model_validate({"issue_commands": {"authorized_users": ["owner"]}})
    assert AgentConfig.model_validate_json(config.model_dump_json()) == config
    for data in ({"authorized_users": ["@owner"]}, {"allow_everyone": True}):
        with pytest.raises(ValidationError):
            IssueCommandsConfig.model_validate(data)
