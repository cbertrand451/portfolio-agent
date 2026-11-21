"""Shared evidence primitives; source bodies are never part of these records."""

from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(Record):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    locator: str


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result
