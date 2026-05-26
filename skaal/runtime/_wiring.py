"""Shared runtime wiring helpers for local and deploy-managed targets."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar, cast

from skaal.errors import RuntimeResourceUnresolved, RuntimeWiringError
from skaal.resources import Resource, ResourceKind
from skaal.runtime._factory import (
    BindingBlobFactoryContext,
    BindingChannelFactoryContext,
    BindingRelationalFactoryContext,
    BindingStoreFactoryContext,
)
from skaal.runtime._registry import RuntimeEnvironmentSettings, get_runtime_target
from skaal.runtime._types import (
    LocalRuntimeTarget,
    RuntimeBackendWireTarget,
    RuntimeChannelWireTarget,
    RuntimeInvokableTarget,
    RuntimeRelationalTarget,
)

if TYPE_CHECKING:
    from skaal.app import App
    from skaal.module import Module
    from skaal.resources import BoundResource
    from skaal.runtime.models import RuntimeBindingManifest


TTarget = TypeVar("TTarget")


@dataclass
class RuntimeResourceIndex:
    """Typed live-object index keyed by Skaal resource id."""

    stores: dict[str, RuntimeBackendWireTarget] = field(
        default_factory=dict[str, RuntimeBackendWireTarget]
    )
    blobs: dict[str, RuntimeBackendWireTarget] = field(
        default_factory=dict[str, RuntimeBackendWireTarget]
    )
    relationals: dict[str, RuntimeRelationalTarget] = field(
        default_factory=dict[str, RuntimeRelationalTarget]
    )
    functions: dict[str, RuntimeInvokableTarget] = field(
        default_factory=dict[str, RuntimeInvokableTarget]
    )
    jobs: dict[str, RuntimeInvokableTarget] = field(
        default_factory=dict[str, RuntimeInvokableTarget]
    )
    channels: dict[str, RuntimeChannelWireTarget] = field(
        default_factory=dict[str, RuntimeChannelWireTarget]
    )
    schedules: dict[str, RuntimeInvokableTarget] = field(
        default_factory=dict[str, RuntimeInvokableTarget]
    )

    def available_ids(self) -> tuple[str, ...]:
        ids = set(self.stores)
        ids.update(self.blobs)
        ids.update(self.relationals)
        ids.update(self.functions)
        ids.update(self.jobs)
        ids.update(self.channels)
        ids.update(self.schedules)
        return tuple(sorted(ids))

    def resolve_store(self, resource_id: str) -> RuntimeBackendWireTarget:
        return _resolve_from_map(resource_id, self.stores, self)

    def resolve_blob(self, resource_id: str) -> RuntimeBackendWireTarget:
        return _resolve_from_map(resource_id, self.blobs, self)

    def resolve_relational(self, resource_id: str) -> RuntimeRelationalTarget:
        return _resolve_from_map(resource_id, self.relationals, self)

    def resolve_channel(self, resource_id: str) -> RuntimeChannelWireTarget:
        return _resolve_from_map(resource_id, self.channels, self)

    def resolve_function(self, resource_id: str) -> RuntimeInvokableTarget:
        return _resolve_from_map(resource_id, self.functions, self)

    def resolve_job(self, resource_id: str) -> RuntimeInvokableTarget:
        return _resolve_from_map(resource_id, self.jobs, self)

    def resolve_schedule(self, resource_id: str) -> RuntimeInvokableTarget:
        return _resolve_from_map(resource_id, self.schedules, self)

    def resolve_local(self, resource: BoundResource) -> LocalRuntimeTarget:
        kind = resource.resource.kind
        resource_id = resource.resource.id
        if kind is ResourceKind.STORE:
            return self.resolve_store(resource_id)
        if kind is ResourceKind.BLOB:
            return self.resolve_blob(resource_id)
        if kind is ResourceKind.RELATIONAL:
            return self.resolve_relational(resource_id)
        if kind is ResourceKind.FUNCTION:
            return self.resolve_function(resource_id)
        if kind is ResourceKind.JOB:
            return self.resolve_job(resource_id)
        if kind is ResourceKind.CHANNEL:
            return self.resolve_channel(resource_id)
        if kind is ResourceKind.SCHEDULE:
            return self.resolve_schedule(resource_id)
        raise RuntimeWiringError(f"Local runtime does not index resources of kind {kind.value!r}.")


def resource_index_for_app(app: App) -> RuntimeResourceIndex:
    """Build one typed live-object index for the full app graph."""
    index = RuntimeResourceIndex()
    _index_module_resources(app, index)
    return index


def resolve_local_resource(
    resource: BoundResource, index: RuntimeResourceIndex
) -> LocalRuntimeTarget:
    """Return the local runtime object for ``resource`` or raise clearly."""
    try:
        return index.resolve_local(resource)
    except RuntimeWiringError as exc:
        raise RuntimeResourceUnresolved(resource.resource.id) from exc


def wire_manifest_bindings(
    app: App,
    *,
    target_name: str,
    manifest: RuntimeBindingManifest,
    env: RuntimeEnvironmentSettings | Mapping[str, str],
    prepare: Callable[[App, RuntimeEnvironmentSettings], None] | None = None,
) -> None:
    """Wire every runtime binding in ``manifest`` onto the live app objects."""
    runtime_target = get_runtime_target(target_name)
    app._autodiscover_declarations()
    actual_environment = (
        env
        if isinstance(env, RuntimeEnvironmentSettings)
        else RuntimeEnvironmentSettings.from_mapping(env)
    )
    if prepare is not None:
        prepare(app, actual_environment)

    resource_index = resource_index_for_app(app)
    for binding in manifest.bindings:
        if binding.connection.kind is ResourceKind.STORE:
            runtime_target.wire_store_binding_from_binding(
                target=resource_index.resolve_store(binding.resource_id),
                binding=binding,
                environment=actual_environment,
            )
            continue
        if binding.connection.kind is ResourceKind.BLOB:
            runtime_target.wire_blob_binding_from_binding(
                target=resource_index.resolve_blob(binding.resource_id),
                binding=binding,
                environment=actual_environment,
            )
            continue
        if binding.connection.kind is ResourceKind.RELATIONAL:
            runtime_target.wire_relational_binding_from_binding(
                target=resource_index.resolve_relational(binding.resource_id),
                binding=binding,
                environment=actual_environment,
            )
            continue
        if binding.connection.kind is ResourceKind.CHANNEL:
            runtime_target.wire_channel_binding_from_binding(
                target=resource_index.resolve_channel(binding.resource_id),
                binding=binding,
                environment=actual_environment,
            )
            continue
        raise RuntimeWiringError(
            f"Runtime target wiring does not support indexed resources of kind {binding.connection.kind.value!r}."
        )


def wire_store_binding(context: BindingStoreFactoryContext[Any]) -> None:
    """Build a store backend and wire it directly onto the live target."""
    backend = get_runtime_target(context.target_name).build_store_backend(context)
    context.target.wire(backend)


def wire_blob_binding(context: BindingBlobFactoryContext[Any]) -> None:
    """Build a blob backend and wire it directly onto the live target."""
    backend = get_runtime_target(context.target_name).build_blob_backend(context)
    context.target.wire(backend)


def wire_channel_binding(context: BindingChannelFactoryContext[Any]) -> None:
    """Build a channel backend and preserve its logical backend name."""
    backend = get_runtime_target(context.target_name).build_channel_backend(context)
    context.target.wire(backend, backend_name=context.backend_name)


def wire_relational_binding(context: BindingRelationalFactoryContext[Any]) -> None:
    """Build a relational backend and bind it through `wire_relational_model`."""
    from skaal.table import wire_relational_model

    backend = get_runtime_target(context.target_name).build_relational_backend(context)
    wire_relational_model(context.target, backend)


def _index_module_resources(module: Module, index: RuntimeResourceIndex) -> None:
    module._autodiscover_declarations()
    for obj in module._storage.values():
        _index_object(obj, index)
    for obj in module._functions.values():
        _index_object(obj, index)
    for obj in module._jobs.values():
        _index_object(obj, index)
    for obj in module._channels.values():
        _index_object(obj, index)
    for obj in module._schedules.values():
        _index_object(obj, index)

    for submodule in module._submodules.values():
        _index_module_resources(submodule, index)


def _index_object(obj: object, index: RuntimeResourceIndex) -> None:
    inferred = getattr(obj, "__skaal_inferred__", None)
    if not isinstance(inferred, Resource):
        return

    if inferred.kind is ResourceKind.STORE:
        index.stores[inferred.id] = cast(RuntimeBackendWireTarget, obj)
        return
    if inferred.kind is ResourceKind.BLOB:
        index.blobs[inferred.id] = cast(RuntimeBackendWireTarget, obj)
        return
    if inferred.kind is ResourceKind.RELATIONAL:
        index.relationals[inferred.id] = cast(RuntimeRelationalTarget, obj)
        return
    if inferred.kind is ResourceKind.CHANNEL:
        index.channels[inferred.id] = cast(RuntimeChannelWireTarget, obj)
        return

    if not callable(obj):
        raise RuntimeWiringError(
            f"Indexed runtime resource {inferred.id!r} of kind {inferred.kind.value!r} "
            "must be callable."
        )

    callable_target = cast(RuntimeInvokableTarget, obj)
    if inferred.kind is ResourceKind.FUNCTION:
        index.functions[inferred.id] = callable_target
        return
    if inferred.kind is ResourceKind.JOB:
        index.jobs[inferred.id] = callable_target
        return
    if inferred.kind is ResourceKind.SCHEDULE:
        index.schedules[inferred.id] = callable_target


def _resolve_from_map(
    resource_id: str,
    mapping: Mapping[str, TTarget],
    index: RuntimeResourceIndex,
) -> TTarget:
    target = mapping.get(resource_id)
    if target is not None:
        return target

    available = ", ".join(index.available_ids()) or "(none)"
    raise RuntimeWiringError(
        f"Runtime binding {resource_id!r} does not match any live app resource. "
        f"Available resource ids: {available}."
    )


__all__ = [
    "RuntimeResourceIndex",
    "resolve_local_resource",
    "resource_index_for_app",
    "wire_blob_binding",
    "wire_channel_binding",
    "wire_manifest_bindings",
    "wire_relational_binding",
    "wire_store_binding",
]
