"""Explicit offline fixture for the local command walkthrough."""

from .config import AgentConfig
from .discovery import Registry
from .github import PublicRepository


def initialize_demo(config: AgentConfig) -> dict:
    discovery = config.discovery
    if (
        config.state_path.exists()
        or discovery is None
        or discovery.account != "demo"
        or discovery.source_repository != "demo/agent"
        or discovery.issue_repository != "demo/approvals"
    ):
        raise ValueError("demo requires a fresh database and the example demo configuration")
    registry = Registry(config.state_path)
    registry.observe(
        "demo",
        [
            PublicRepository(
                id=1,
                full_name="demo/project",
                private=False,
                fork=False,
                archived=False,
                size=0,
            )
        ],
    )
    with registry.transaction() as db:
        db.execute("INSERT INTO notifications VALUES(1,'demo/approvals','linked',1)")
    return {"status": "demo_initialized", "repository": "demo/project", "issue_number": 1}
