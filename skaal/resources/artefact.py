"""`Artefact` and `ArtefactPlan` — the build layer's view of a `BoundPlan`.

Multiple bound resources share an `Artefact` when their handler /
pyproject / source-tree shape is identical (ADR 043 §3.7). The build
layer groups by `fingerprint`; the resulting `ArtefactPlan` is what the
synth code consults to choose an image URI per bound resource.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class Artefact(BaseModel):
    """One buildable Docker image + its build context."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    fingerprint: str
    base_image: str
    build_context: Path
    bound_resources: tuple[str, ...]


class ArtefactPlan(BaseModel):
    """The build layer's view of a `BoundPlan`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    artefacts: tuple[Artefact, ...]
    bindings: Mapping[str, str]


__all__ = ["Artefact", "ArtefactPlan"]
