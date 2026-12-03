"""Explicit preference history and bounded, reproducible briefs for future artwork."""

import time
from typing import Literal

from pydantic import Field, model_validator

from .artwork import identity
from .config import RepositoryName
from .content_models import Digest, Target
from .evidence import Record


class FeedbackError(ValueError):
    pass


Category = Literal["visual", "layout", "interaction", "writing", "accuracy", "replacement"]


class Preference(Record):
    repository: RepositoryName | None = None
    target: Target | None = None
    category: Category
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,49}$")
    disposition: Literal["prefer", "avoid", "correct", "replace", "retract"]
    value: str = Field(default="", max_length=600)
    references: tuple[Digest, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def valid_value(self):
        if self.disposition == "retract":
            if self.value or self.references:
                raise ValueError("retraction carries no replacement value")
        elif not self.value.strip() or any(ord(c) < 32 and c != "\n" for c in self.value):
            raise ValueError("readable feedback required")
        if len(set(self.references)) != len(self.references):
            raise ValueError("duplicate reference")
        return self

    @property
    def slot(self):
        return (
            self.repository.casefold() if self.repository else None,
            self.target,
            self.category,
            self.key,
        )


class FeedbackEntry(Record):
    preference: Preference
    previous: Digest | None = None
    recorded_at: int = Field(ge=0, strict=True)
    source: Literal["trusted_cli"] = "trusted_cli"


# These are the user's direction, not approvals of any output or mandatory palettes.
BASELINE = (
    (
        "visual",
        "pixel_detail",
        "Fine, visible crisp pixels; layered texture, highlights, midtones, "
        "cast shadows and depth.",
    ),
    (
        "visual",
        "consistency",
        "Comparable detail, shading and finish across projects; "
        "varied palettes, subjects and moods.",
    ),
    (
        "visual",
        "hero_title",
        "Large original dimensional pixel lettering with shaded faces and patterned texture; "
        "preserve semantic headings.",
    ),
    (
        "visual",
        "mood",
        "Cozy is optional. Bold, energetic, technical, atmospheric "
        "and dramatic scenes are welcome.",
    ),
    (
        "layout",
        "project_cover",
        "Each project has its own cover composition; layout may vary by project.",
    ),
    (
        "layout",
        "collectible_card",
        "Upright framed collectible cards with layered pixel borders and shaded edges; "
        "large title centered in the focal area.",
    ),
    ("layout", "card_description", "Smaller description in a bottom panel or underneath the card."),
    (
        "visual",
        "reference_boundary",
        "References guide original work; their branding, characters "
        "and copy are not production assets.",
    ),
    (
        "visual",
        "final_reference",
        "Final visual polish follows the separately built main portfolio. "
        "Existing scenes and mock art remain prototypes.",
    ),
    (
        "writing",
        "readability",
        "Use Pixelify Sans as the standard readable font across all project pages, "
        "including body copy, buttons and supporting text; retain semantic text alternatives.",
    ),
    (
        "layout",
        "project_individuality",
        "Choose layouts, interactive metaphors and components for each project's own subject. "
        "The Illini basketball trail is specific to that project, not a universal template. "
        "Other projects can use different structures, including different kinds of trails.",
    ),
)


class BriefItem(Record):
    category: Category
    key: str
    disposition: Literal["prefer", "avoid", "correct", "replace"]
    value: str
    source_sha256: Digest
    references: tuple[Digest, ...] = ()


class StyleBrief(Record):
    contract: Literal["portfolio-style-brief-v1"] = "portfolio-style-brief-v1"
    repository: RepositoryName
    target: Target
    memory_revision: Digest
    items: tuple[BriefItem, ...] = Field(max_length=64)
    publication_authorized: Literal[False] = False

    @model_validator(mode="after")
    def bounded(self):
        if len({(x.category, x.key) for x in self.items}) != len(self.items):
            raise ValueError("duplicate brief slot")
        if len(self.model_dump_json().encode()) > 16000:
            raise ValueError("style brief too large")
        return self


def read_entries(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='feedback_schema'").fetchone():
        return []
    if [row[0] for row in db.execute("SELECT version FROM feedback_schema")] != [1]:
        raise FeedbackError("feedback_schema_invalid")
    entries, latest, previous_time = [], {}, 0
    for expected, row in enumerate(
        db.execute("SELECT * FROM feedback_entries ORDER BY sequence"), 1
    ):
        entry = FeedbackEntry.model_validate_json(row["payload"])
        key = identity(entry.model_dump(mode="json"))
        if (
            row["sequence"] != expected
            or row["entry_sha256"] != key
            or entry.previous != latest.get(entry.preference.slot)
            or entry.recorded_at < previous_time
            or expected > 512
        ):
            raise FeedbackError("feedback_history_invalid")
        latest[entry.preference.slot] = key
        entries.append((key, entry))
        previous_time = entry.recorded_at
    return entries


def memory_revision(entries):
    return identity([key for key, _ in entries])


class FeedbackMemory:
    schema = "feedback_schema"
    backup_label = "feedback"

    def __init__(self, config, database, clock=time.time):
        self.config, self.database, self.clock = config, database, clock

    def history(self):
        with self.database.transaction(readonly=True) as db:
            entries = read_entries(db)
        return {
            "revision": memory_revision(entries),
            "entries": [
                {"entry_sha256": key, **entry.model_dump(mode="json")} for key, entry in entries
            ],
            "publication_authorized": False,
        }

    def record(self, preference, revision, *, apply=False):
        preference = Preference.model_validate(preference)
        with self.database.transaction(readonly=True) as db:
            entries = read_entries(db)
        current = memory_revision(entries)
        if revision != current:
            raise FeedbackError("feedback_revision_changed")
        latest = next(
            ((key, e) for key, e in reversed(entries) if e.preference.slot == preference.slot), None
        )
        if latest and latest[1].preference == preference:
            return {
                "revision": current,
                "entry_sha256": latest[0],
                "changed": False,
                "publication_authorized": False,
            }
        if len(entries) >= 512:
            raise FeedbackError("feedback_history_full")
        entry = FeedbackEntry(
            preference=preference,
            previous=latest[0] if latest else None,
            recorded_at=max(int(self.clock()), entries[-1][1].recorded_at if entries else 0),
        )
        key = identity(entry.model_dump(mode="json"))
        if apply:
            from .design_reviews import DesignReviews

            DesignReviews._backup(self)
            with self.database.transaction() as db:
                if memory_revision(read_entries(db)) != current:
                    raise FeedbackError("feedback_revision_changed")
                db.execute("CREATE TABLE IF NOT EXISTS feedback_schema (version INTEGER NOT NULL)")
                if not db.execute("SELECT 1 FROM feedback_schema").fetchone():
                    db.execute("INSERT INTO feedback_schema VALUES (1)")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS feedback_entries "
                    "(sequence INTEGER PRIMARY KEY, entry_sha256 TEXT NOT NULL, "
                    "payload TEXT NOT NULL)"
                )
                db.execute(
                    "INSERT INTO feedback_entries VALUES (?,?,?)",
                    (len(entries) + 1, key, entry.model_dump_json()),
                )
        return {
            "revision": memory_revision([*entries, (key, entry)]) if apply else current,
            "entry_sha256": key,
            "changed": apply,
            "apply_required": not apply,
            "preference": preference.model_dump(mode="json"),
            "publication_authorized": False,
        }

    def brief(self, repository, target):
        with self.database.transaction(readonly=True) as db:
            entries = read_entries(db)
        values = {
            (category, key): BriefItem(
                category=category,
                key=key,
                disposition="prefer",
                value=value,
                source_sha256=identity(
                    {"baseline": 1, "category": category, "key": key, "value": value}
                ),
            )
            for category, key, value in BASELINE
        }
        latest = {}
        for key, entry in entries:
            latest[entry.preference.slot] = (key, entry.preference)
        # Global/both, global/target, project/both, project/target, in that order.
        for scope, selected_target in (
            (None, None),
            (None, target),
            (repository.casefold(), None),
            (repository.casefold(), target),
        ):
            for (repo, item_target, category, name), (key, pref) in latest.items():
                if (repo, item_target) != (scope, selected_target) or pref.disposition == "retract":
                    continue
                values[(category, name)] = BriefItem(
                    category=category,
                    key=name,
                    disposition=pref.disposition,
                    value=pref.value,
                    source_sha256=key,
                    references=pref.references,
                )
        return StyleBrief(
            repository=repository,
            target=target,
            memory_revision=memory_revision(entries),
            items=tuple(values[key] for key in sorted(values)),
        )
