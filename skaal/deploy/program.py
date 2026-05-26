"""`pulumi_program_for(bound, env, build_dir)` — the deploy-side entry point.

The Pulumi Automation API expects a parameterless callable that runs
inside its stack context. `pulumi_program_for` returns that callable as a
closure capturing `bound`, `env`, and the `build_dir` produced by
`build_artefacts(...)`.

The closure does *not* hardcode any cloud target. It asks the registry
for the `DeployTarget` matching `env.target` and dispatches through that
target's `lookup_synth(...)` method. A new target plugs in by:

1. Creating `skaal/deploy/<target>/` with one `SynthModule` subclass per
   backend (Lambda-shaped synths inherit from `LambdaSynth`)
2. Constructing a `BaseDeployTarget` subclass via `from_classes(...)`
   and calling `register_target(...)` at module import time
3. Importing the new target package so registration runs

The `pulumi` / `pulumi_aws` / `pulumi_docker` imports are deferred until
the closure is *invoked*. Building the closure itself works without the
optional extras installed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path

from skaal._optional import SkaalExtra
from skaal.deploy._protocol import SynthContext, SynthResult, TargetConfig
from skaal.deploy._registry import get_target
from skaal.deploy.build import _slug_for as _slug_for_resource
from skaal.errors import MissingExtraError, SkaalDeployError
from skaal.resources import BoundPlan, BoundResource, Environment, ResourceKind, Target

PulumiProgram = Callable[[], None]


_STORAGE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.STORE,
        ResourceKind.RELATIONAL,
        ResourceKind.BLOB,
        ResourceKind.CHANNEL,
        ResourceKind.SECRET,
    }
)

_COMPUTE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.FUNCTION,
        ResourceKind.ASGI_SERVICE,
        ResourceKind.SCHEDULE,
        ResourceKind.JOB,
    }
)


def pulumi_program_for(bound: BoundPlan, env: Environment, build_dir: Path) -> PulumiProgram:
    """Return a parameterless Pulumi program callable for `bound`.

    Args:
        bound: The bound plan whose resources will be provisioned.
        env: The active environment. `env.target` picks the deploy
            target via the registry.
        build_dir: The directory `build_artefacts(...)` wrote to. Each
            compute synth uses ``build_dir / <resource_slug>`` as its
            Docker build context.

    Returns:
        A callable Pulumi can invoke inside its stack context.
    """

    def program() -> None:
        # Import the target package eagerly so it registers itself.
        _import_target_package(env)
        target = get_target(env.target)
        _require_extras(target.required_extras())
        results = synthesize_stack(bound, env, build_dir)
        _export_stack_outputs(bound, results)

    return program


def synthesize_stack(bound: BoundPlan, env: Environment, build_dir: Path) -> dict[str, SynthResult]:
    """Walk `bound.resources` and dispatch each through `env.target`'s synths.

    When `bound.edges` is populated, resources synthesize in topological
    levels derived from those dependencies. Edge direction follows the
    resource-graph model: `source_id` depends on `target_id`, so targets
    synthesize before their sources. When the plan has no edges yet, the
    driver falls back to the historical storage-first / compute-second
    ordering so current Phase 2 plans keep working. Externals are
    skipped: they are user-supplied connections identified by
    `external_name`, not resources Skaal provisions itself.

    Returns:
        Mapping of resource id → `SynthResult` for every resource that
        was synthesised. The driver does not include externals.

    Raises:
        SkaalDeployError: If a resource names a backend that the target
            does not know how to synthesise.
    """
    target = get_target(env.target)
    target_config = target.config_for(env)
    peers: dict[str, SynthResult] = {}
    synthesis_state: dict[str, object] = {}

    for level in _synthesis_levels(bound):
        _synthesise_level(
            bound,
            env,
            build_dir,
            peers,
            synthesis_state,
            target_config,
            level=level,
        )

    return peers


def _synthesise_level(
    bound: BoundPlan,
    env: Environment,
    build_dir: Path,
    peers: dict[str, SynthResult],
    state: dict[str, object],
    config: TargetConfig,
    *,
    level: tuple[BoundResource, ...],
) -> None:
    target = get_target(env.target)
    for resource in level:
        synth_fn = target.lookup_synth(resource.backend)
        if synth_fn is None:
            raise SkaalDeployError(
                f"Target {env.target.value!r} has no synth registered for "
                f"backend {resource.backend!r} (resource "
                f"{resource.resource.id!r}). Registered backends: "
                f"{', '.join(sorted(target.supported_backends())) or '(none)'}."
            )
        ctx = _context_for(bound, resource, env, build_dir, peers, state, config)
        peers[ctx.resource_id] = synth_fn(ctx)


def _synthesis_levels(bound: BoundPlan) -> tuple[tuple[BoundResource, ...], ...]:
    resources = tuple(resource for resource in bound.resources if not resource.external)
    if not bound.edges:
        return _fallback_levels(resources)

    resources_by_id = {resource.resource.id: resource for resource in resources}
    all_resources_by_id = {resource.resource.id: resource for resource in bound.resources}
    pending = dict.fromkeys(resources_by_id, 0)
    dependents: dict[str, list[str]] = {resource_id: [] for resource_id in resources_by_id}

    for edge in bound.edges:
        source = all_resources_by_id.get(edge.source_id)
        if source is None:
            raise SkaalDeployError(
                f"BoundPlan edge references unknown source resource {edge.source_id!r}."
            )
        target = all_resources_by_id.get(edge.target_id)
        if target is None:
            raise SkaalDeployError(
                f"BoundPlan edge references unknown target resource {edge.target_id!r}."
            )
        if source.external or target.external:
            continue
        pending[source.resource.id] += 1
        dependents[target.resource.id].append(source.resource.id)

    remaining = set(resources_by_id)
    levels: list[tuple[BoundResource, ...]] = []
    while remaining:
        ready = tuple(
            resource
            for resource in resources
            if resource.resource.id in remaining and pending[resource.resource.id] == 0
        )
        if not ready:
            cycle = ", ".join(sorted(remaining))
            raise SkaalDeployError(
                f"BoundPlan edges contain a dependency cycle between deployable resources: {cycle}."
            )
        levels.append(ready)
        for resource in ready:
            remaining.remove(resource.resource.id)
            for dependent_id in dependents[resource.resource.id]:
                pending[dependent_id] -= 1

    return tuple(levels)


def _fallback_levels(
    resources: tuple[BoundResource, ...],
) -> tuple[tuple[BoundResource, ...], ...]:
    storage = tuple(resource for resource in resources if resource.resource.kind in _STORAGE_KINDS)
    compute = tuple(resource for resource in resources if resource.resource.kind in _COMPUTE_KINDS)
    return tuple(level for level in (storage, compute) if level)


def _context_for(
    bound: BoundPlan,
    resource: BoundResource,
    env: Environment,
    build_dir: Path,
    peers: Mapping[str, SynthResult],
    state: dict[str, object],
    config: TargetConfig,
) -> SynthContext[TargetConfig]:
    return SynthContext(
        bound=bound,
        resource=resource,
        env=env,
        build_dir=build_dir,
        resource_slug=_slug_for_resource(resource),
        peers=peers,
        state=state,
        config=config,
    )


def _import_target_package(env: Environment) -> None:
    """Best-effort import of the per-target package so it self-registers.

    The registry is populated by the side effect of importing
    `skaal.deploy.<target>`. We map each `Target` enum value to a
    package path so the program callable can trigger registration on
    demand instead of forcing the whole CLI to import every target's
    optional extras upfront.
    """
    package = f"skaal.deploy.{env.target.value}"
    try:
        __import__(package)
    except ImportError as exc:
        raise MissingExtraError(
            f"Could not import deploy target {env.target.value!r} "
            f"(`{package}`). Install the matching optional extras "
            f"(e.g. `pip install 'skaal[{_deploy_extra_for_target(env.target).value}]'`)."
        ) from exc


def _require_extras(extras: tuple[str, ...]) -> None:
    """Verify every required-extra module is importable."""
    missing: list[str] = []
    for module in extras:
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        raise MissingExtraError(
            "`skaal deploy` requires additional SDKs. Install them with "
            f"`pip install 'skaal[{_deploy_extra_for_modules(missing).value}]'` "
            f"(missing modules: {', '.join(missing)})."
        )


def _deploy_extra_for_target(target: Target) -> SkaalExtra:
    """Return the install bundle that enables deploys for `target`."""
    if target is Target.AWS:
        return SkaalExtra.AWS_DEPLOY
    if target is Target.GCP:
        return SkaalExtra.GCP_DEPLOY
    return SkaalExtra.DEPLOY


def _deploy_extra_for_modules(missing: list[str]) -> SkaalExtra:
    """Infer the best install hint from missing Pulumi provider modules."""
    missing_set = set(missing)
    if "pulumi_gcp" in missing_set:
        return SkaalExtra.GCP_DEPLOY
    if {"pulumi_aws", "pulumi_random"} & missing_set:
        return SkaalExtra.AWS_DEPLOY
    return SkaalExtra.DEPLOY


def _export_stack_outputs(bound: BoundPlan, results: Mapping[str, SynthResult]) -> None:
    """Export any user-facing stack outputs advertised by synth results."""
    import pulumi

    scoped_outputs: dict[str, object] = {}
    key_counts: dict[str, int] = {}

    for resource in bound.resources:
        result = results.get(resource.resource.id)
        if result is None:
            continue
        slug = _normalize_output_key(_slug_for_resource(resource))
        for key, value in result.outputs.items():
            normalized_key = _normalize_output_key(key)
            scoped_outputs[f"{slug}_{normalized_key}"] = value
            key_counts[normalized_key] = key_counts.get(normalized_key, 0) + 1

    for key, value in scoped_outputs.items():
        pulumi.export(key, value)

    if not scoped_outputs:
        return

    if any(count == 1 for count in key_counts.values()):
        for resource in bound.resources:
            result = results.get(resource.resource.id)
            if result is None:
                continue
            for key, value in result.outputs.items():
                normalized_key = _normalize_output_key(key)
                if key_counts.get(normalized_key) == 1:
                    pulumi.export(normalized_key, value)


def _normalize_output_key(raw: str) -> str:
    """Return a Pulumi-export key safe for CLI display and shell use."""
    normalized = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_")
    return normalized or "output"


__all__ = ["PulumiProgram", "pulumi_program_for", "synthesize_stack"]
