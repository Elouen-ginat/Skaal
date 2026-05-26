"""The Skaal Python API: the canonical layer the CLI is a thin renderer over.

Every command behaviour (`build`, `deploy`, `destroy`, `run`, `doctor`,
`stubs`, `init`) lives directly under `skaal.api` and is the single
source of truth — the CLI verbs in `skaal.cli.*` add the Rich console
rendering and Typer confirmation prompts on top of these functions, and
no command logic is duplicated.

Progress lines and Pulumi streaming output flow through the optional
``on_output`` callback; confirmation of destructive operations flows
through the optional ``confirm`` callback. The API itself imports
neither `rich` nor `typer`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._commands import (
    BuildResult,
    ConfirmHook,
    DeployResult,
    DestroyResult,
    DoctorReport,
    EnvironmentStatus,
    OutputHook,
    StubResult,
    StubSource,
    ToolchainStatus,
    build,
    deploy,
    destroy,
    doctor,
    find_source,
    init,
    locate,
    plan,
    resources,
    run,
    stubs,
)
from ._loader import (
    AppRef,
    AppSpec,
    LoadedPlan,
    load_app,
    load_plan,
    resolve_app,
    resolve_app_spec,
    resolve_app_with_spec,
)
from ._plan import PlanChange, PlanDiff, diff_bound_plans, diff_plan, render_plan_diff_markdown
from ._resource_map import ResourceMap, ResourceMapEntry
from ._trace import SourceMatch, resolve_trace

if TYPE_CHECKING:
    from ._where import Location

__all__ = [
    "AppRef",
    "AppSpec",
    "BuildResult",
    "ConfirmHook",
    "DeployResult",
    "DestroyResult",
    "DoctorReport",
    "EnvironmentStatus",
    "LoadedPlan",
    "Location",
    "OutputHook",
    "PlanChange",
    "PlanDiff",
    "ResourceMap",
    "ResourceMapEntry",
    "SourceMatch",
    "StubResult",
    "StubSource",
    "ToolchainStatus",
    "build",
    "deploy",
    "destroy",
    "diff_bound_plans",
    "diff_plan",
    "doctor",
    "find_source",
    "init",
    "load_app",
    "load_plan",
    "locate",
    "plan",
    "render_plan_diff_markdown",
    "resolve_app",
    "resolve_app_spec",
    "resolve_app_with_spec",
    "resolve_trace",
    "resources",
    "run",
    "stubs",
]


def __getattr__(name: str):
    if name == "Location":
        from ._where import Location as _Location

        globals()["Location"] = _Location
        return _Location
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
