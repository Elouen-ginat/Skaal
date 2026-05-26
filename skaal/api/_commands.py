"""Command implementations — canonical layer for build/deploy/destroy/run/doctor/stubs.

The CLI verbs in `skaal.cli.*` import these functions and add the Rich
console rendering and Typer-style confirmation prompts on top. The API
itself never instantiates a Console, never calls `typer.confirm`, and
never imports `rich` or `typer`.

Progress and Pulumi streaming output flow through the optional
``on_output: Callable[[str], None]`` hook; confirmation of destructive
Pulumi operations flows through the optional
``confirm: Callable[[str], bool]`` hook. When either hook is omitted the
operation runs silently and auto-approves.
"""

from __future__ import annotations

import logging
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Any, Never, TypeAlias

from skaal._optional import SkaalExtra
from skaal.errors import SkaalConfigError, SkaalDeployError
from skaal.resources import (
    BoundPlan,
    Environment,
    LockEntry,
    LockFile,
    Target,
)
from skaal.settings import get_settings

from ._loader import (
    AppRef,
    AppSpec,
    load_plan,
    resolve_app,
    resolve_app_with_spec,
)

if TYPE_CHECKING:
    from skaal.app import App
    from skaal.deploy import BuildManifest, PulumiProgram
    from skaal.stubs import StubManifest

StubSource: TypeAlias = "str | Path"
OutputHook: TypeAlias = "Callable[[str], None] | None"
ConfirmHook: TypeAlias = "Callable[[str], bool] | None"


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BuildResult:
    """Result of `build`."""

    app_spec: AppSpec
    bound: BoundPlan
    env: Environment
    build_dir: Path
    manifest: BuildManifest


@dataclass(frozen=True)
class DeployResult:
    """Result of `deploy`."""

    build: BuildResult
    preview: bool
    lock_updated: bool
    lock: LockFile


@dataclass(frozen=True)
class DestroyResult:
    """Result of `destroy`."""

    build: BuildResult
    stack_name: str


@dataclass(frozen=True)
class ToolchainStatus:
    """Local toolchain probe results."""

    python_version: str
    skaal_version: str
    pulumi_path: str | None
    docker_path: str | None
    docker_daemon: str


@dataclass(frozen=True)
class EnvironmentStatus:
    """Per-environment probe results."""

    env_name: str
    target: str
    region: str | None
    aws_auth_source: str | None
    gcp_auth_source: str | None
    gcp_project: str | None


@dataclass(frozen=True)
class DoctorReport:
    """Structured doctor output: toolchain plus zero-or-more environments."""

    toolchain: ToolchainStatus
    environments: tuple[EnvironmentStatus, ...]


@dataclass(frozen=True)
class StubResult:
    """Result of `stubs`."""

    app_name: str
    package_name: str
    out_dir: Path
    manifest: StubManifest


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def init() -> Never:
    """Raise the same not-yet-implemented error as `skaal init`."""
    raise NotImplementedError(
        "`skaal init` is not yet implemented in 0.4.0-alpha. "
        "The project scaffolder is rewritten in Phase 5 of ADR 028."
    )


def doctor(
    *,
    app: AppRef | AppSpec | None = None,
    env_name: str | None = None,
) -> DoctorReport:
    """Probe the local toolchain and (optionally) one or all declared envs."""
    from skaal.binding._probe import detect_docker_daemon

    toolchain = ToolchainStatus(
        python_version=sys.version.split()[0],
        skaal_version=_skaal_version(),
        pulumi_path=shutil.which("pulumi"),
        docker_path=shutil.which("docker"),
        docker_daemon=detect_docker_daemon(),
    )
    if app is None:
        return DoctorReport(toolchain=toolchain, environments=())

    skaal_app = resolve_app(app)
    envs = _doctor_envs(skaal_app, env_name)
    return DoctorReport(
        toolchain=toolchain,
        environments=tuple(_environment_status(env) for env in envs),
    )


def build(
    target: AppRef | AppSpec | None,
    *,
    env_name: str | None = "local",
    lock_path: Path | None = None,
    out_dir: Path | None = None,
    python_version: str = "3.11",
    dev: bool = False,
) -> BuildResult:
    """Render deploy artefacts from a bound plan."""
    from skaal.deploy import build_artefacts

    app_spec, skaal_app = resolve_app_with_spec(target)
    loaded = load_plan(skaal_app, env_name, lock_path=lock_path, fallback_env="local")
    resolved_out = get_settings().resolve_out_dir(out_dir, loaded.env.name)
    build_dir = build_artefacts(
        loaded.bound,
        loaded.env,
        app_spec,
        out_dir=resolved_out,
        python_version=python_version,
        dev=dev,
    )
    return BuildResult(
        app_spec=app_spec,
        bound=loaded.bound,
        env=loaded.env,
        build_dir=build_dir,
        manifest=_load_build_manifest(build_dir),
    )


def deploy(
    target: AppRef | AppSpec | None,
    *,
    env_name: str | None = "prod",
    lock_path: Path | None = None,
    out_dir: Path | None = None,
    preview: bool = False,
    dev: bool = False,
    on_output: OutputHook = None,
    confirm: ConfirmHook = None,
) -> DeployResult:
    """Render artefacts, invoke Pulumi, and update `skaal.lock`."""
    from skaal.deploy import pulumi_program_for

    resolved_lock = get_settings().resolve_lock(lock_path)
    build_result = build(
        target,
        env_name=env_name,
        lock_path=resolved_lock,
        out_dir=out_dir,
        dev=dev,
    )
    existing_lock = LockFile.load(resolved_lock)
    program = pulumi_program_for(build_result.bound, build_result.env, build_result.build_dir)
    _run_pulumi(
        bound=build_result.bound,
        env=build_result.env,
        program=program,
        preview=preview,
        on_output=on_output,
        confirm=confirm,
    )
    _write_lock_pins(build_result.bound, build_result.env, lock_path=resolved_lock)
    updated_lock = LockFile.load(resolved_lock)
    return DeployResult(
        build=build_result,
        preview=preview,
        lock_updated=updated_lock.entries != existing_lock.entries,
        lock=updated_lock,
    )


def destroy(
    target: AppRef | AppSpec | None,
    *,
    env_name: str | None = "prod",
    lock_path: Path | None = None,
    out_dir: Path | None = None,
    dev: bool = False,
    on_output: OutputHook = None,
    confirm: ConfirmHook = None,
) -> DestroyResult:
    """Render artefacts, destroy the Pulumi stack, and remove the stack record."""
    from skaal.deploy import pulumi_program_for

    build_result = build(
        target,
        env_name=env_name,
        lock_path=lock_path,
        out_dir=out_dir,
        dev=dev,
    )
    _destroy_pulumi(
        bound=build_result.bound,
        env=build_result.env,
        program=pulumi_program_for(build_result.bound, build_result.env, build_result.build_dir),
        on_output=on_output,
        confirm=confirm,
    )
    return DestroyResult(
        build=build_result,
        stack_name=f"{build_result.bound.app}-{build_result.env.name}",
    )


def run(
    target: AppRef | AppSpec | None,
    *,
    env_name: str | None = "local",
    lock_path: Path | None = None,
    host: str | None = None,
    port: int | None = None,
) -> None:
    """Run a Skaal app locally.

    `host` and `port` fall back to `[tool.skaal].run.host` /
    `[tool.skaal].run.port` when not given, matching the CLI.
    """
    skaal_app = resolve_app(target)
    bound = load_plan(skaal_app, env_name, lock_path=lock_path, fallback_env="local").bound
    settings = get_settings()
    resolved_host = host if host is not None else settings.run.host
    resolved_port = port if port is not None else settings.run.port

    logging.getLogger("skaal").info(
        "Serving app %r (env=%s, fingerprint=%s) on %s:%d",
        skaal_app.name,
        bound.environment,
        bound.bound_fingerprint,
        resolved_host,
        resolved_port,
    )

    from skaal.runtime import LocalRuntime

    LocalRuntime.from_bound_plan(bound, skaal_app).serve(host=resolved_host, port=resolved_port)


def stubs(
    source: StubSource,
    out_dir: Path,
    *,
    package_name: str | None = None,
) -> StubResult:
    """Emit a typed `.pyi` package describing a Skaal app."""
    from skaal.stubs import StubManifest as _StubManifest
    from skaal.stubs import discover_app, emit_stubs

    skaal_app = discover_app(source)
    package = package_name or out_dir.resolve().name
    written = emit_stubs(app=skaal_app, out_dir=out_dir, package_name=package)
    manifest_path = written / "_manifest.json"
    manifest = _StubManifest.from_json(manifest_path.read_text(encoding="utf-8"))
    return StubResult(
        app_name=skaal_app.name,
        package_name=package,
        out_dir=written,
        manifest=manifest,
    )


# ---------------------------------------------------------------------------
# Inspection helpers (plan / resources / find_source / locate)
# ---------------------------------------------------------------------------


def plan(
    target: AppRef,
    *,
    env_name: str = "local",
    lock_path: Path = Path("skaal.lock"),
) -> PlanDiff:
    """Return the lock diff for `target`."""
    from ._plan import diff_plan

    loaded = load_plan(resolve_app(target), env_name, lock_path=lock_path)
    return diff_plan(loaded.bound, LockFile.load(lock_path))


def resources(
    target: AppRef,
    *,
    env_name: str = "local",
    lock_path: Path = Path("skaal.lock"),
    out_path: Path | None = None,
) -> ResourceMap:
    """Return and optionally persist the source-to-resource map for `target`."""
    from ._resource_map import ResourceMap as _ResourceMap

    loaded = load_plan(resolve_app(target), env_name, lock_path=lock_path)
    resource_map = _ResourceMap.for_bound_plan(loaded.bound)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(resource_map.to_json(), encoding="utf-8")
    return resource_map


def find_source(
    needle: str,
    target: AppRef,
    *,
    env_name: str = "local",
    lock_path: Path = Path("skaal.lock"),
) -> SourceMatch:
    """Resolve a resource id or log line back to a source location."""
    from ._trace import resolve_trace

    loaded = load_plan(resolve_app(target), env_name, lock_path=lock_path)
    return resolve_trace(needle, loaded.bound)


def locate(
    resource_id: str,
    target: AppRef,
    *,
    env_name: str = "prod",
    lock_path: Path = Path("skaal.lock"),
) -> Location:
    """Resolve a resource id to its deployed cloud-console URL."""
    from ._where import resolve_where

    loaded = load_plan(resolve_app(target), env_name, lock_path=lock_path)
    return resolve_where(resource_id, loaded.bound, loaded.env)


# ---------------------------------------------------------------------------
# Pulumi orchestration (shared by deploy / destroy)
# ---------------------------------------------------------------------------


def _run_pulumi(
    *,
    bound: BoundPlan,
    env: Environment,
    program: PulumiProgram,
    preview: bool,
    on_output: OutputHook,
    confirm: ConfirmHook,
) -> None:
    """Invoke the Pulumi Automation API against `program`."""
    from skaal._optional import optional_import
    from skaal._pulumi import apply_pulumi_defaults
    from skaal.deploy import get_target
    from skaal.preflight import run_preflight

    apply_pulumi_defaults(on_output)
    run_preflight(bound=bound, env=env, on_output=on_output)

    auto = optional_import(
        "pulumi.automation",
        extra=_deploy_extra_for_target(env.target),
        feature="`skaal deploy`",
    )

    target = get_target(env.target)

    project_name = bound.app or "skaal"
    stack_name = target.stack_name(bound, env)
    _emit(on_output, f"Pulumi stack {stack_name} (project={project_name})")

    stack = auto.create_or_select_stack(
        stack_name=stack_name,
        project_name=project_name,
        program=program,
    )
    for key, value in target.stack_config(env).items():
        stack.set_config(key, auto.ConfigValue(value=value))

    sink: Callable[[str], None] = on_output or _noop_output
    try:
        if preview:
            stack.preview(on_output=sink)
        else:
            if confirm is not None and not confirm(
                f"Apply {stack_name!r} to target {env.target.value!r}?"
            ):
                raise SkaalDeployError(f"Deploy aborted: user declined {stack_name!r}.")
            result = stack.up(on_output=sink)
            _emit_stack_outputs(result.outputs, on_output)
    except auto.CommandError as exc:  # pragma: no cover - network/integration path
        raise SkaalDeployError(f"Pulumi {('preview' if preview else 'up')} failed: {exc}") from exc


def _destroy_pulumi(
    *,
    bound: BoundPlan,
    env: Environment,
    program: PulumiProgram,
    on_output: OutputHook,
    confirm: ConfirmHook,
) -> None:
    """Invoke the Pulumi Automation API to destroy and remove an existing stack."""
    from skaal._optional import optional_import
    from skaal._pulumi import apply_pulumi_defaults
    from skaal.deploy import get_target

    apply_pulumi_defaults(on_output)
    auto = optional_import(
        "pulumi.automation",
        extra=_deploy_extra_for_target(env.target),
        feature="`skaal destroy`",
    )

    target = get_target(env.target)

    project_name = bound.app or "skaal"
    stack_name = target.stack_name(bound, env)
    _emit(on_output, f"Pulumi stack {stack_name} (project={project_name})")

    try:
        stack = auto.select_stack(
            stack_name=stack_name,
            project_name=project_name,
            program=program,
        )
    except Exception as exc:  # pragma: no cover - network/integration path
        raise SkaalDeployError(
            f"Could not open Pulumi stack {stack_name!r} for project {project_name!r}: {exc}"
        ) from exc

    for key, value in target.stack_config(env).items():
        stack.set_config(key, auto.ConfigValue(value=value))

    sink: Callable[[str], None] = on_output or _noop_output
    try:
        if confirm is not None and not confirm(
            f"Destroy {stack_name!r} on target {env.target.value!r}?"
        ):
            raise SkaalDeployError(f"Destroy aborted: user declined {stack_name!r}.")
        stack.destroy(on_output=sink, remove=True, program=program)
    except auto.CommandError as exc:  # pragma: no cover - network/integration path
        raise SkaalDeployError(f"Pulumi destroy failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _emit(hook: OutputHook, line: str) -> None:
    """Forward `line` to `hook` when one was supplied."""
    if hook is not None:
        hook(line)


def _noop_output(_line: str) -> None:
    """Discard streamed output when no hook was supplied."""


def _deploy_extra_for_target(target: Target) -> SkaalExtra:
    """Return the install bundle that enables deploy automation for `target`."""
    if target is Target.AWS:
        return SkaalExtra.AWS_DEPLOY
    if target is Target.GCP:
        return SkaalExtra.GCP_DEPLOY
    return SkaalExtra.DEPLOY


def _emit_stack_outputs(outputs: Mapping[str, Any] | None, on_output: OutputHook) -> None:
    """Emit exported stack outputs through the progress hook."""
    if not outputs or on_output is None:
        return
    rendered = [
        (key, str(getattr(outputs[key], "value", outputs[key])))
        for key in sorted(outputs)
        if getattr(outputs[key], "value", outputs[key]) is not None
    ]
    if not rendered:
        return
    on_output("Stack outputs:")
    for key, value in rendered:
        on_output(f"  {key} = {value}")


def _write_lock_pins(bound: BoundPlan, env: Environment, *, lock_path: Path) -> None:
    """Pin every non-external bound resource into `skaal.lock`."""
    existing = LockFile.load(lock_path)
    new_entries = dict(existing.entries)
    now = datetime.now(UTC)
    for resource in bound.resources:
        if resource.external:
            continue
        key = (env.name, resource.resource.id)
        if key in new_entries:
            continue
        new_entries[key] = LockEntry(
            backend=resource.backend,
            region=resource.region,
            pinned_at=now,
            pinned_by="skaal-deploy",
            fingerprint=bound.bound_fingerprint or None,
        )

    if new_entries != existing.entries:
        updated = LockFile(version=existing.version, entries=new_entries)
        updated.save(lock_path)


def _load_build_manifest(build_dir: Path) -> BuildManifest:
    """Read the rendered `manifest.json` next to a build."""
    from skaal.deploy import BuildManifest as _BuildManifest

    manifest_path = build_dir / "manifest.json"
    return _BuildManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))


def _skaal_version() -> str:
    try:
        return version("skaal")
    except PackageNotFoundError as exc:  # pragma: no cover
        raise RuntimeError("Skaal package metadata is not available.") from exc


def _doctor_envs(skaal_app: App, env_name: str | None) -> tuple[Environment, ...]:
    """Pick the environments `doctor` should report on."""
    resolved = env_name if env_name is not None else get_settings().default_environment
    if resolved is not None:
        if resolved not in skaal_app.envs:
            valid = ", ".join(sorted(skaal_app.envs)) or "(none)"
            raise SkaalConfigError(
                f"environment {resolved!r} not declared on app {skaal_app.name!r}. "
                f"Defined: {valid}."
            )
        return (skaal_app.envs[resolved],)
    return tuple(skaal_app.envs.values())


def _environment_status(env: Environment) -> EnvironmentStatus:
    """Probe one environment for the doctor report."""
    from skaal.binding._probe import (
        detect_aws_auth,
        detect_gcp_auth,
        resolve_aws_region,
        resolve_gcp_project,
    )

    aws_auth: str | None = None
    gcp_auth: str | None = None
    gcp_project: str | None = None
    region = env.region
    if env.target is Target.AWS:
        aws_auth = detect_aws_auth()
        region = env.region or resolve_aws_region(None)
    elif env.target is Target.GCP:
        gcp_auth = detect_gcp_auth()
        gcp_project = resolve_gcp_project(env)
    return EnvironmentStatus(
        env_name=env.name,
        target=env.target.value,
        region=region,
        aws_auth_source=aws_auth,
        gcp_auth_source=gcp_auth,
        gcp_project=gcp_project,
    )


if TYPE_CHECKING:
    from ._plan import PlanDiff
    from ._resource_map import ResourceMap
    from ._trace import SourceMatch
    from ._where import Location
