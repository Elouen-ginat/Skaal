"""Resolve deployed resources to cloud-console URLs.

The core module ships built-in AWS console URL resolvers, but the lookup
surface is extensible so plugins can teach `skaal where` about additional
provider resource types without patching Skaal itself.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, Any, TypeAlias, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.deploy import get_target
from skaal.deploy._protocol import ConsoleUrlResolver
from skaal.errors import SkaalDeployError
from skaal.resources import BoundPlan, BoundResource, Environment, ResourceKind, Target

if TYPE_CHECKING:
    from skaal.deploy._protocol import DeployTarget

StackMapping: TypeAlias = Mapping[str, Any]
_WHERE_LOCK = Lock()
_CONSOLE_URLS: dict[Target, dict[str, ConsoleUrlResolver]] = {}
_RESOURCE_TYPE_PREFERENCES: dict[Target, dict[ResourceKind, tuple[str, ...]]] = {}


@dataclass(frozen=True)
class Location:
    """One resolved deployed-resource location."""

    resource: BoundResource
    stack_name: str
    provider_type: str
    console_url: str
    physical_id: str | None


def resolve_where(resource_id: str, bound: BoundPlan, env: Environment) -> Location:
    """Resolve `resource_id` to its cloud-console URL.

    Args:
        resource_id: Bound resource id to resolve.
        bound: Bound plan for the target app/environment.
        env: Active environment.

    Returns:
        The resolved deployed-resource location.

    Raises:
        ValueError: If the resource is unknown, external, unsupported, or not found in state.
        MissingExtraError: If the deploy extras needed to inspect the stack are missing.
        SkaalDeployError: If the stack export cannot be read.
    """
    resource = _bound_resource(resource_id, bound)
    if resource.external:
        msg = f"Resource {resource_id!r} is external and has no Skaal-managed deployed resource."
        raise ValueError(msg)

    stack_name = _stack_name(bound, env)
    deployment = _load_stack_deployment(bound, env, stack_name=stack_name)
    deployed = _select_deployed_resource(resource, deployment, target=env.target)
    console_url = _console_url_for_target(deployed, target=env.target, region=env.region)
    return Location(
        resource=resource,
        stack_name=stack_name,
        provider_type=str(_field(deployed, "type") or ""),
        console_url=console_url,
        physical_id=_physical_id(deployed),
    )


def _bound_resource(resource_id: str, bound: BoundPlan) -> BoundResource:
    for resource in bound.resources:
        if resource.resource.id == resource_id:
            return resource
    known_ids = ", ".join([resource.resource.id for resource in bound.resources[:5]])
    suffix = ", ..." if len(bound.resources) > 5 else ""
    raise ValueError(
        f"Could not resolve {resource_id!r} to a known resource id. "
        f"Expected one of: {known_ids or '(no resources)'}{suffix}."
    )


def _stack_name(bound: BoundPlan, env: Environment) -> str:
    try:
        target = get_target(env.target)
    except Exception:
        return f"{bound.app}-{env.name}"
    return target.stack_name(bound, env)


def _load_stack_deployment(bound: BoundPlan, env: Environment, *, stack_name: str) -> StackMapping:
    auto = optional_import(
        "pulumi.automation",
        extra=_deploy_extra_for_target(env.target),
        feature="`skaal where`",
    )

    project_name = bound.app or "skaal"
    try:
        stack = auto.select_stack(
            stack_name=stack_name,
            project_name=project_name,
            program=lambda: None,
        )
    except Exception as exc:  # pragma: no cover - integration path
        raise SkaalDeployError(
            f"Could not open Pulumi stack {stack_name!r} for project {project_name!r}: {exc}"
        ) from exc

    try:
        exported = stack.export_stack()
    except Exception as exc:  # pragma: no cover - integration path
        raise SkaalDeployError(f"Could not export Pulumi stack {stack_name!r}: {exc}") from exc

    deployment = _field(_coerce_mapping(exported), "deployment")
    return _coerce_mapping(deployment if deployment is not None else exported)


def _select_deployed_resource(
    resource: BoundResource,
    deployment: StackMapping,
    *,
    target: Target,
) -> StackMapping:
    resources = _deployment_resources(deployment)
    candidates = [
        state
        for state in resources
        if _skaal_resource_id(state) == resource.resource.id
        and _field(state, "type") not in {"pulumi:pulumi:Stack"}
    ]
    if not candidates:
        raise ValueError(
            f"Pulumi stack state does not contain a deployed resource tagged with "
            f"`skaal:resource_id={resource.resource.id}`."
        )

    preferred = _resource_type_preferences(target).get(resource.resource.kind, ())
    for preferred_type in preferred:
        for state in candidates:
            if _field(state, "type") == preferred_type:
                return state
    return candidates[0]


def _deployment_resources(deployment: StackMapping) -> tuple[StackMapping, ...]:
    resources = _field(deployment, "resources")
    if isinstance(resources, (list, tuple)):
        typed_resources = cast(tuple[object, ...] | list[object], resources)
        return tuple(_coerce_mapping(resource) for resource in typed_resources)
    nested = _field(deployment, "deployment")
    if nested is not None:
        return _deployment_resources(_coerce_mapping(nested))
    return ()


def _skaal_resource_id(state: StackMapping) -> str | None:
    for container_name in ("outputs", "inputProperties", "inputs"):
        resource_id = _tagged_resource_id(_coerce_mapping(_field(state, container_name)))
        if resource_id is not None:
            return resource_id
    return None


def _tagged_resource_id(container: StackMapping) -> str | None:
    for tag_field in ("tags", "tagsAll"):
        tags = _field(container, tag_field)
        if isinstance(tags, Mapping):
            typed_tags = cast(Mapping[str, Any], tags)
            resource_id = typed_tags.get("skaal:resource_id")
            if isinstance(resource_id, str):
                return resource_id
    return None


def _console_url_for_target(state: StackMapping, *, target: Target, region: str | None) -> str:
    raw_resource_type = _field(state, "type")
    resource_type = str(raw_resource_type) if raw_resource_type is not None else ""
    outputs = _coerce_mapping(_field(state, "outputs"))
    resolver = _console_url_resolvers(target).get(resource_type)
    if resolver is not None:
        return resolver(outputs, region)
    msg = (
        f"`skaal where` does not support generating console URLs for "
        f"target {target.value!r} resource type {resource_type!r}. "
        "Import the target package or install a plugin that registers a resolver."
    )
    raise ValueError(msg)


def _physical_id(state: StackMapping) -> str | None:
    outputs = _coerce_mapping(_field(state, "outputs"))
    for key in ("id", "name", "arn", "url"):
        value = _field(outputs, key)
        if isinstance(value, str) and value:
            return value
    value = _field(state, "id")
    return value if isinstance(value, str) and value else None


def _coerce_mapping(value: object) -> StackMapping:
    """Best-effort mapping view for Pulumi export values.

    Pulumi's export surface may hand back plain dicts or lightweight objects.
    Returning an empty dict for unsupported values keeps downstream lookups
    deterministic and lets the caller surface one domain-specific error rather
    than an attribute/type failure from the normalisation layer.
    """
    if isinstance(value, Mapping):
        return cast(StackMapping, value)
    if hasattr(value, "__dict__"):
        return cast(StackMapping, vars(value))
    return {}


def _field(container: StackMapping, key: str) -> Any:
    return container.get(key)


def _deploy_extra_for_target(target: Target) -> SkaalExtra:
    """Return the install bundle that enables deploy lookups for `target`."""
    if target is Target.AWS:
        return SkaalExtra.AWS_DEPLOY
    if target is Target.GCP:
        return SkaalExtra.GCP_DEPLOY
    return SkaalExtra.DEPLOY


def register_console_url(
    target: Target,
    provider_type: str,
    resolver: Callable[[Mapping[str, Any], str | None], str],
) -> None:
    """Register a console URL resolver for one provider resource type."""
    _ensure_plugins_loaded()
    with _WHERE_LOCK:
        _CONSOLE_URLS.setdefault(target, {})[provider_type] = resolver


def register_resource_type_preference(
    target: Target,
    kind: ResourceKind,
    provider_type: str,
) -> None:
    """Prefer `provider_type` when one resource kind has multiple Pulumi resources.

    Plugin-contributed preferences are prepended so the newest explicit
    registration wins over older defaults for the same target/kind pair.
    """
    _ensure_plugins_loaded()
    with _WHERE_LOCK:
        target_preferences = _RESOURCE_TYPE_PREFERENCES.setdefault(target, {})
        current = target_preferences.get(kind, ())
        if provider_type not in current:
            target_preferences[kind] = (provider_type, *current)


def _console_url_resolvers(target: Target) -> dict[str, ConsoleUrlResolver]:
    _ensure_plugins_loaded()
    resolvers: dict[str, ConsoleUrlResolver] = {}
    resolvers.update(_builtin_console_url_resolvers(target))
    target_impl = _get_deploy_target_safely(target)
    if target_impl is not None:
        with contextlib.suppress(ImportError):
            resolvers.update(target_impl.where_console_url_resolvers())
    with _WHERE_LOCK:
        resolvers.update(_CONSOLE_URLS.get(target, {}))
    return resolvers


def _resource_type_preferences(target: Target) -> dict[ResourceKind, tuple[str, ...]]:
    _ensure_plugins_loaded()
    preferences = _builtin_resource_type_preferences(target)
    target_impl = _get_deploy_target_safely(target)
    target_preferences: Mapping[ResourceKind, tuple[str, ...]] = {}
    if target_impl is not None:
        with contextlib.suppress(ImportError):
            target_preferences = cast(
                Mapping[ResourceKind, tuple[str, ...]],
                target_impl.where_resource_type_preferences(),
            )
    for kind, target_preference in target_preferences.items():
        current = preferences.get(kind, ())
        merged = [*target_preference, *current]
        preferences[kind] = tuple(dict.fromkeys(merged))
    with _WHERE_LOCK:
        for kind, overlay in _RESOURCE_TYPE_PREFERENCES.get(target, {}).items():
            current = preferences.get(kind, ())
            # Plugin registrations stay authoritative over built-in target metadata.
            # `dict.fromkeys(...)` deduplicates while preserving overlay-first order.
            preferences[kind] = tuple(dict.fromkeys([*overlay, *current]))
    return preferences


def _get_deploy_target_safely(target: Target) -> DeployTarget | None:
    """Return the registered deploy target, or None when its extras are missing.

    `get_target` already imports the built-in `skaal.deploy.<target>` module
    on cache miss; this helper just turns the "not installed" case into a
    None so the where-lookup can fall back to the built-in metadata.
    """
    try:
        return get_target(target)
    except SkaalDeployError:
        return None


def _builtin_console_url_resolvers(target: Target) -> dict[str, ConsoleUrlResolver]:
    """Return built-in `where` resolvers without importing optional deploy extras.

    `skaal where` should remain able to render known console URLs even when the
    full deploy target package cannot import because Pulumi provider SDKs are
    absent. Keep this fallback narrow and static so read-only lookup paths do
    not depend on optional deployment dependencies.
    """
    if target is not Target.AWS:
        if target is not Target.GCP:
            return {}
        try:
            from skaal.deploy.gcp._where import GCP_CONSOLE_URLS
        except ImportError:
            return {}
        return dict(GCP_CONSOLE_URLS)
    try:
        from skaal.deploy.aws._where import AWS_CONSOLE_URLS
    except ImportError:
        return {}
    return dict(AWS_CONSOLE_URLS)


def _builtin_resource_type_preferences(target: Target) -> dict[ResourceKind, tuple[str, ...]]:
    """Return built-in `where` type preferences without importing optional synths."""
    if target is Target.AWS:
        try:
            from skaal.deploy.aws._where import AWS_RESOURCE_TYPE_PREFERENCES
        except ImportError:
            return {}
        return dict(AWS_RESOURCE_TYPE_PREFERENCES)
    if target is Target.GCP:
        try:
            from skaal.deploy.gcp._where import GCP_RESOURCE_TYPE_PREFERENCES
        except ImportError:
            return {}
        return dict(GCP_RESOURCE_TYPE_PREFERENCES)
    return {}


def _ensure_plugins_loaded() -> None:
    """Trigger lazy plugin discovery so `where` extensions register themselves."""
    from skaal.plugins import load_plugins

    load_plugins()


def _reset_for_tests() -> None:
    """Reset plugin-contributed `where` extensions."""
    with _WHERE_LOCK:
        _CONSOLE_URLS.clear()
        _RESOURCE_TYPE_PREFERENCES.clear()


__all__ = [
    "Location",
    "register_console_url",
    "register_resource_type_preference",
    "resolve_where",
]
