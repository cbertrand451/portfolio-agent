"""Pure Issue-command contract; no event authentication, state changes, or network I/O.

The future ingress adapter must authenticate event provenance and obtain the actor
from trusted GitHub metadata before calling parse_authorized_command. An allowlist
comparison is authorization, not proof of identity.
"""

import re
from enum import StrEnum

from .config import IssueCommandsConfig

MAX_COMMAND_BODY = 4096


class CommandError(ValueError):
    """Fixed safe error codes; never echo an untrusted comment or actor."""


class UpdateTarget(StrEnum):
    CASE_STUDY = "case_study"
    CARD = "card"


class PortfolioCommand(StrEnum):
    READY = "ready"
    DEFER = "defer"
    IGNORE = "ignore"
    UPDATE = "update"
    UPDATE_CARD = "update-card"
    UPDATE_ALL = "update-all"
    STATUS = "status"

    @property
    def targets(self) -> tuple[UpdateTarget, ...]:
        """Requested generation scope, never permission to publish or redesign."""
        if self in {self.READY, self.UPDATE_ALL}:
            return (UpdateTarget.CASE_STUDY, UpdateTarget.CARD)
        if self == self.UPDATE:
            return (UpdateTarget.CASE_STUDY,)
        if self == self.UPDATE_CARD:
            return (UpdateTarget.CARD,)
        return ()


def parse_command(body: str) -> PortfolioCommand | None:
    """Accept one standalone, lowercase command with no arguments or extra prose.

    Ordinary comments (including Markdown quotes and code fences) return None.
    Comments starting with /portfolio but not matching the contract fail closed.
    Parsing alone grants no authority and never identifies the source repository.
    """
    if len(body) > MAX_COMMAND_BODY:
        raise CommandError("command_body_too_large")
    text = body.strip(" \t\r\n")
    if not text.startswith("/portfolio"):
        return None
    match = re.fullmatch(r"/portfolio[ \t]+([a-z-]+)", text, flags=re.ASCII)
    if match is None:
        raise CommandError("invalid_command")
    try:
        return PortfolioCommand(match.group(1))
    except ValueError:
        raise CommandError("unsupported_command") from None


def parse_authorized_command(
    body: str, *, verified_actor: str, config: IssueCommandsConfig
) -> PortfolioCommand | None:
    """Authorize an independently verified GitHub login before parsing its comment.

    Do not populate verified_actor from comment text or an unauthenticated payload.
    No role, mention, repository owner, or default username bypasses the allowlist.
    """
    if verified_actor.casefold() not in {user.casefold() for user in config.authorized_users}:
        raise CommandError("unauthorized_actor")
    return parse_command(body)
