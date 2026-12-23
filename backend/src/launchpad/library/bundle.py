"""Curated guides on disk: the research, an editor's review of it, and nothing that is computed.

Scores, times and actors are left out on purpose. They are worked out on load, so a change to the
scoring rules reaches every guide and no file can carry a stale or hand-tuned number.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from pydantic import Field

from ..domain.assemble import assemble
from ..domain.evidence import Claim, Source, Strict
from ..domain.guide import (
    Guide,
    GuideDraft,
    Observation,
    Origin,
    PathDraft,
    ProviderProfile,
    StepDraft,
)

DATA = Path(__file__).parent / "data"


class Correction(Strict):
    """Something the agents got wrong or missed, and what the review did about it."""

    what: str
    fix: str


class ReviewRecord(Strict):
    on: date
    corrections: list[Correction] = Field(default_factory=list)


class Bundle(Strict):
    provider: ProviderProfile
    researched_at: datetime
    model: str | None = None
    review: ReviewRecord | None = None
    draft: GuideDraft
    observations: list[Observation]
    claims: list[Claim]
    sources: list[Source]

    def to_guide(self) -> Guide:
        notes = (
            [f"Corrected in review: {c.what} {c.fix}" for c in self.review.corrections]
            if (self.review)
            else []
        )
        return assemble(
            provider=self.provider,
            draft=self.draft,
            claims=self.claims,
            sources=self.sources,
            observations=self.observations,
            origin=Origin.CURATED,
            generated_at=self.researched_at,
            model=self.model,
            notes=notes,
        )

    @classmethod
    def from_guide(cls, guide: Guide) -> Bundle:
        paths = [
            PathDraft(
                **p.model_dump(include={"key", "name", "choose_when", "outcome", "facts"}),
                steps=[
                    StepDraft(**s.model_dump(include=set(StepDraft.model_fields))) for s in p.steps
                ],
            )
            for p in guide.paths
        ]
        shared = set(GuideDraft.model_fields) - {"paths"}
        return cls(
            provider=guide.provider,
            researched_at=guide.provenance.generated_at,
            model=guide.provenance.model,
            draft=GuideDraft(**guide.model_dump(include=shared), paths=paths),
            observations=guide.observations,
            claims=guide.claims,
            sources=guide.sources,
        )

    def write(self, path: Path) -> None:
        body = self.model_dump(mode="json", exclude_defaults=False)
        path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n")


def load_bundle(path: Path) -> Bundle:
    return Bundle.model_validate_json(path.read_text())


def load_library(folder: Path = DATA) -> dict[str, Bundle]:
    return {p.stem: load_bundle(p) for p in sorted(folder.glob("*.json"))}
