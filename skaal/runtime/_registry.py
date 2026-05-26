"""Runtime-target registry for local and deploy-managed bootstrap layers.

The deploy registry maps `Target` enums to synth containers. The
runtime side needs a parallel seam so built-in code and plugins can
contribute:

- local per-kind adapters (used by `LocalRuntime.from_bound_plan(...)`)
- cold-start binding wirers (used by deploy-managed runtimes like AWS)
- backend factories keyed by `(ResourceKind, backend_name)`

The registry is intentionally small and runtime-only. Target-owned entry
points such as `skaal.runtime.local.dispatch.dispatch_for(...)` and
`skaal.runtime.aws.wire_app_from_environment(...)` delegate into this
layer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING, Any, cast

from skaal.errors import RuntimeAdapterMissing, RuntimeWiringError, SkaalConfigError
from skaal.resources import ResourceKind
from skaal.runtime._factory import (
    BigQueryRuntimeConfig,
    BindingBlobBackendFactoryRegistration,
    BindingBlobFactoryContext,
    BindingChannelBackendFactoryRegistration,
    BindingChannelFactoryContext,
    BindingRelationalBackendFactoryRegistration,
    BindingRelationalFactoryContext,
    BindingStoreBackendFactoryRegistration,
    BindingStoreFactoryContext,
    BlobAdapterFn,
    BlobBackendFactoryFn,
    BlobBindingWiringFn,
    ChannelAdapterFn,
    ChannelBackendFactoryFn,
    ChannelBindingWiringFn,
    FilesystemBlobRuntimeConfig,
    InProcessChannelRuntimeConfig,
    LocalBlobBackendFactoryRegistration,
    LocalChannelBackendFactoryRegistration,
    LocalRelationalBackendFactoryRegistration,
    LocalRuntimeConfig,
    LocalStoreBackendFactoryRegistration,
    RedisRuntimeConfig,
    RelationalAdapterFn,
    RelationalBackendFactoryFn,
    RelationalBindingWiringFn,
    RuntimeAdapterFn,
    RuntimeBackendFactoryFn,
    RuntimeBindingWiringFn,
    RuntimeEnvironmentSettings,
    SqliteRuntimeConfig,
    StoreAdapterFn,
    StoreBackendFactoryFn,
    StoreBindingWiringFn,
    coerce_environment,
)
from skaal.runtime._types import (
    RuntimeBackendWireTarget,
    RuntimeChannelWireTarget,
    RuntimeRelationalTarget,
)
from skaal.runtime.models import (
    BlobConnectionRef,
    ChannelConnectionRef,
    RelationalConnectionRef,
    RuntimeResourceBinding,
    StoreConnectionRef,
)

if TYPE_CHECKING:
    from skaal.resources import BoundResource


def _adapter_map() -> dict[ResourceKind, RuntimeAdapterFn]:
    return {}


def _store_backend_factory_map() -> dict[
    str,
    LocalStoreBackendFactoryRegistration[Any] | BindingStoreBackendFactoryRegistration[Any],
]:
    return {}


def _blob_backend_factory_map() -> dict[
    str,
    LocalBlobBackendFactoryRegistration[Any] | BindingBlobBackendFactoryRegistration[Any],
]:
    return {}


def _relational_backend_factory_map() -> dict[
    str,
    LocalRelationalBackendFactoryRegistration[Any]
    | BindingRelationalBackendFactoryRegistration[Any],
]:
    return {}


def _channel_backend_factory_map() -> dict[
    str,
    LocalChannelBackendFactoryRegistration[Any] | BindingChannelBackendFactoryRegistration[Any],
]:
    return {}


@dataclass
class RuntimeTargetRegistration:
    """Mutable registration bucket for one runtime target."""

    name: str
    store_adapter_fn: StoreAdapterFn | None = None
    blob_adapter_fn: BlobAdapterFn | None = None
    relational_adapter_fn: RelationalAdapterFn | None = None
    channel_adapter_fn: ChannelAdapterFn | None = None
    other_adapters: dict[ResourceKind, Any] = field(default_factory=_adapter_map)
    store_binding_wirer_fn: StoreBindingWiringFn | None = None
    blob_binding_wirer_fn: BlobBindingWiringFn | None = None
    relational_binding_wirer_fn: RelationalBindingWiringFn | None = None
    channel_binding_wirer_fn: ChannelBindingWiringFn | None = None
    store_backend_factories: dict[
        str,
        LocalStoreBackendFactoryRegistration[Any] | BindingStoreBackendFactoryRegistration[Any],
    ] = field(default_factory=_store_backend_factory_map)
    blob_backend_factories: dict[
        str,
        LocalBlobBackendFactoryRegistration[Any] | BindingBlobBackendFactoryRegistration[Any],
    ] = field(default_factory=_blob_backend_factory_map)
    relational_backend_factories: dict[
        str,
        LocalRelationalBackendFactoryRegistration[Any]
        | BindingRelationalBackendFactoryRegistration[Any],
    ] = field(default_factory=_relational_backend_factory_map)
    channel_backend_factories: dict[
        str,
        LocalChannelBackendFactoryRegistration[Any] | BindingChannelBackendFactoryRegistration[Any],
    ] = field(default_factory=_channel_backend_factory_map)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def register_store_adapter(self, adapter: StoreAdapterFn) -> None:
        with self._lock:
            self.store_adapter_fn = adapter

    def register_blob_adapter(self, adapter: BlobAdapterFn) -> None:
        with self._lock:
            self.blob_adapter_fn = adapter

    def register_relational_adapter(self, adapter: RelationalAdapterFn) -> None:
        with self._lock:
            self.relational_adapter_fn = adapter

    def register_channel_adapter(self, adapter: ChannelAdapterFn) -> None:
        with self._lock:
            self.channel_adapter_fn = adapter

    def register_adapter(self, kind: ResourceKind, adapter: Any) -> None:
        if kind is ResourceKind.STORE:
            self.register_store_adapter(cast(StoreAdapterFn, adapter))
            return
        if kind is ResourceKind.BLOB:
            self.register_blob_adapter(cast(BlobAdapterFn, adapter))
            return
        if kind is ResourceKind.RELATIONAL:
            self.register_relational_adapter(cast(RelationalAdapterFn, adapter))
            return
        if kind is ResourceKind.CHANNEL:
            self.register_channel_adapter(cast(ChannelAdapterFn, adapter))
            return
        with self._lock:
            self.other_adapters[kind] = cast(RuntimeAdapterFn, adapter)

    def store_adapter(self) -> StoreAdapterFn:
        adapter = self.store_adapter_fn
        if adapter is None:
            raise RuntimeAdapterMissing(ResourceKind.STORE.value)
        return adapter

    def blob_adapter(self) -> BlobAdapterFn:
        adapter = self.blob_adapter_fn
        if adapter is None:
            raise RuntimeAdapterMissing(ResourceKind.BLOB.value)
        return adapter

    def relational_adapter(self) -> RelationalAdapterFn:
        adapter = self.relational_adapter_fn
        if adapter is None:
            raise RuntimeAdapterMissing(ResourceKind.RELATIONAL.value)
        return adapter

    def channel_adapter(self) -> ChannelAdapterFn:
        adapter = self.channel_adapter_fn
        if adapter is None:
            raise RuntimeAdapterMissing(ResourceKind.CHANNEL.value)
        return adapter

    def adapter_for(self, kind: ResourceKind) -> RuntimeAdapterFn:
        if kind is ResourceKind.STORE:
            return cast(RuntimeAdapterFn, self.store_adapter())
        if kind is ResourceKind.BLOB:
            return cast(RuntimeAdapterFn, self.blob_adapter())
        if kind is ResourceKind.RELATIONAL:
            return cast(RuntimeAdapterFn, self.relational_adapter())
        if kind is ResourceKind.CHANNEL:
            return cast(RuntimeAdapterFn, self.channel_adapter())
        adapter = self.other_adapters.get(kind)
        if adapter is None:
            raise RuntimeAdapterMissing(kind.value)
        return cast(RuntimeAdapterFn, adapter)

    def register_store_binding_wirer(self, wirer: StoreBindingWiringFn) -> None:
        with self._lock:
            self.store_binding_wirer_fn = wirer

    def register_blob_binding_wirer(self, wirer: BlobBindingWiringFn) -> None:
        with self._lock:
            self.blob_binding_wirer_fn = wirer

    def register_relational_binding_wirer(self, wirer: RelationalBindingWiringFn) -> None:
        with self._lock:
            self.relational_binding_wirer_fn = wirer

    def register_channel_binding_wirer(self, wirer: ChannelBindingWiringFn) -> None:
        with self._lock:
            self.channel_binding_wirer_fn = wirer

    def register_binding_wirer(self, kind: ResourceKind, wirer: Any) -> None:
        if kind is ResourceKind.STORE:
            self.register_store_binding_wirer(cast(StoreBindingWiringFn, wirer))
            return
        if kind is ResourceKind.BLOB:
            self.register_blob_binding_wirer(cast(BlobBindingWiringFn, wirer))
            return
        if kind is ResourceKind.RELATIONAL:
            self.register_relational_binding_wirer(cast(RelationalBindingWiringFn, wirer))
            return
        if kind is ResourceKind.CHANNEL:
            self.register_channel_binding_wirer(cast(ChannelBindingWiringFn, wirer))
            return
        raise RuntimeWiringError(
            f"Runtime target {self.name!r} has no binding wirer for {kind.value!r}."
        )

    def store_binding_wirer(self) -> StoreBindingWiringFn:
        wirer = self.store_binding_wirer_fn
        if wirer is None:
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} has no binding wirer for {ResourceKind.STORE.value!r}."
            )
        return wirer

    def blob_binding_wirer(self) -> BlobBindingWiringFn:
        wirer = self.blob_binding_wirer_fn
        if wirer is None:
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} has no binding wirer for {ResourceKind.BLOB.value!r}."
            )
        return wirer

    def relational_binding_wirer(self) -> RelationalBindingWiringFn:
        wirer = self.relational_binding_wirer_fn
        if wirer is None:
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} has no binding wirer for {ResourceKind.RELATIONAL.value!r}."
            )
        return wirer

    def channel_binding_wirer(self) -> ChannelBindingWiringFn:
        wirer = self.channel_binding_wirer_fn
        if wirer is None:
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} has no binding wirer for {ResourceKind.CHANNEL.value!r}."
            )
        return wirer

    def binding_wirer_for(self, kind: ResourceKind) -> RuntimeBindingWiringFn:
        if kind is ResourceKind.STORE:
            return cast(RuntimeBindingWiringFn, self.store_binding_wirer())
        if kind is ResourceKind.BLOB:
            return cast(RuntimeBindingWiringFn, self.blob_binding_wirer())
        if kind is ResourceKind.RELATIONAL:
            return cast(RuntimeBindingWiringFn, self.relational_binding_wirer())
        if kind is ResourceKind.CHANNEL:
            return cast(RuntimeBindingWiringFn, self.channel_binding_wirer())
        raise RuntimeWiringError(
            f"Runtime target {self.name!r} has no binding wirer for {kind.value!r}."
        )

    def register_store_backend_factory(
        self,
        backend_name: str,
        factory: StoreBackendFactoryFn,
        *,
        config_cls: type[LocalRuntimeConfig] | None = None,
        connection_cls: type[StoreConnectionRef] | None = None,
    ) -> None:
        if (config_cls is None) == (connection_cls is None):
            raise RuntimeWiringError(
                "Store backend registration must declare exactly one of `config_cls` or `connection_cls`."
            )
        with self._lock:
            if config_cls is not None:
                self.store_backend_factories[backend_name] = LocalStoreBackendFactoryRegistration(
                    config_cls=config_cls,
                    factory=cast(Callable[[Any], Any], factory),
                )
                return
            assert connection_cls is not None
            self.store_backend_factories[backend_name] = BindingStoreBackendFactoryRegistration(
                connection_cls=connection_cls,
                factory=cast(Callable[[Any], Any], factory),
            )

    def register_blob_backend_factory(
        self,
        backend_name: str,
        factory: BlobBackendFactoryFn,
        *,
        config_cls: type[LocalRuntimeConfig] | None = None,
        connection_cls: type[BlobConnectionRef] | None = None,
    ) -> None:
        if (config_cls is None) == (connection_cls is None):
            raise RuntimeWiringError(
                "Blob backend registration must declare exactly one of `config_cls` or `connection_cls`."
            )
        with self._lock:
            if config_cls is not None:
                self.blob_backend_factories[backend_name] = LocalBlobBackendFactoryRegistration(
                    config_cls=config_cls,
                    factory=cast(Callable[[Any], Any], factory),
                )
                return
            assert connection_cls is not None
            self.blob_backend_factories[backend_name] = BindingBlobBackendFactoryRegistration(
                connection_cls=connection_cls,
                factory=cast(Callable[[Any], Any], factory),
            )

    def register_relational_backend_factory(
        self,
        backend_name: str,
        factory: RelationalBackendFactoryFn,
        *,
        config_cls: type[LocalRuntimeConfig] | None = None,
        connection_cls: type[RelationalConnectionRef] | None = None,
    ) -> None:
        if (config_cls is None) == (connection_cls is None):
            raise RuntimeWiringError(
                "Relational backend registration must declare exactly one of `config_cls` or `connection_cls`."
            )
        with self._lock:
            if config_cls is not None:
                self.relational_backend_factories[backend_name] = (
                    LocalRelationalBackendFactoryRegistration(
                        config_cls=config_cls,
                        factory=cast(Callable[[Any], Any], factory),
                    )
                )
                return
            assert connection_cls is not None
            self.relational_backend_factories[backend_name] = (
                BindingRelationalBackendFactoryRegistration(
                    connection_cls=connection_cls,
                    factory=cast(Callable[[Any], Any], factory),
                )
            )

    def register_channel_backend_factory(
        self,
        backend_name: str,
        factory: ChannelBackendFactoryFn,
        *,
        config_cls: type[LocalRuntimeConfig] | None = None,
        connection_cls: type[ChannelConnectionRef] | None = None,
    ) -> None:
        if (config_cls is None) == (connection_cls is None):
            raise RuntimeWiringError(
                "Channel backend registration must declare exactly one of `config_cls` or `connection_cls`."
            )
        with self._lock:
            if config_cls is not None:
                self.channel_backend_factories[backend_name] = (
                    LocalChannelBackendFactoryRegistration(
                        config_cls=config_cls,
                        factory=cast(Callable[[Any], Any], factory),
                    )
                )
                return
            assert connection_cls is not None
            self.channel_backend_factories[backend_name] = BindingChannelBackendFactoryRegistration(
                connection_cls=connection_cls,
                factory=cast(Callable[[Any], Any], factory),
            )

    def register_backend_factory(
        self,
        kind: ResourceKind,
        backend_name: str,
        factory: Any,
        *,
        config_cls: type[LocalRuntimeConfig] | None = None,
        connection_cls: type[Any] | None = None,
    ) -> None:
        if kind is ResourceKind.STORE:
            self.register_store_backend_factory(
                backend_name,
                cast(StoreBackendFactoryFn, factory),
                config_cls=config_cls,
                connection_cls=cast(type[StoreConnectionRef] | None, connection_cls),
            )
            return
        if kind is ResourceKind.BLOB:
            self.register_blob_backend_factory(
                backend_name,
                cast(BlobBackendFactoryFn, factory),
                config_cls=config_cls,
                connection_cls=cast(type[BlobConnectionRef] | None, connection_cls),
            )
            return
        if kind is ResourceKind.RELATIONAL:
            self.register_relational_backend_factory(
                backend_name,
                cast(RelationalBackendFactoryFn, factory),
                config_cls=config_cls,
                connection_cls=cast(type[RelationalConnectionRef] | None, connection_cls),
            )
            return
        if kind is ResourceKind.CHANNEL:
            self.register_channel_backend_factory(
                backend_name,
                cast(ChannelBackendFactoryFn, factory),
                config_cls=config_cls,
                connection_cls=cast(type[ChannelConnectionRef] | None, connection_cls),
            )
            return
        raise RuntimeWiringError(
            f"Runtime target {self.name!r} does not support backend factories for {kind.value!r}."
        )

    def has_backend_factory(self, kind: ResourceKind, backend_name: str) -> bool:
        if kind is ResourceKind.STORE:
            return backend_name in self.store_backend_factories
        if kind is ResourceKind.BLOB:
            return backend_name in self.blob_backend_factories
        if kind is ResourceKind.RELATIONAL:
            return backend_name in self.relational_backend_factories
        if kind is ResourceKind.CHANNEL:
            return backend_name in self.channel_backend_factories
        return False

    def build_store_backend(self, context: BindingStoreFactoryContext[Any]) -> Any:
        entry = self._require_store_binding_entry(context.backend_name)
        return entry.factory(context)

    def build_blob_backend(self, context: BindingBlobFactoryContext[Any]) -> Any:
        entry = self._require_blob_binding_entry(context.backend_name)
        return entry.factory(context)

    def build_relational_backend(self, context: BindingRelationalFactoryContext[Any]) -> Any:
        entry = self._require_relational_binding_entry(context.backend_name)
        return entry.factory(context)

    def build_channel_backend(self, context: BindingChannelFactoryContext[Any]) -> Any:
        entry = self._require_channel_binding_entry(context.backend_name)
        return entry.factory(context)

    def build_store_backend_from_planned_resource(
        self,
        *,
        backend_name: str,
        target: RuntimeBackendWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self._require_store_local_entry(backend_name).build(
            target_name=self.name,
            backend_name=backend_name,
            target=target,
            planned_resource=planned_resource,
        )

    def build_blob_backend_from_planned_resource(
        self,
        *,
        backend_name: str,
        target: RuntimeBackendWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self._require_blob_local_entry(backend_name).build(
            target_name=self.name,
            backend_name=backend_name,
            target=target,
            planned_resource=planned_resource,
        )

    def build_relational_backend_from_planned_resource(
        self,
        *,
        backend_name: str,
        target: RuntimeRelationalTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self._require_relational_local_entry(backend_name).build(
            target_name=self.name,
            backend_name=backend_name,
            target=target,
            planned_resource=planned_resource,
        )

    def build_channel_backend_from_planned_resource(
        self,
        *,
        backend_name: str,
        target: RuntimeChannelWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self._require_channel_local_entry(backend_name).build(
            target_name=self.name,
            backend_name=backend_name,
            target=target,
            planned_resource=planned_resource,
        )

    def wire_store_binding_from_binding(
        self,
        *,
        target: RuntimeBackendWireTarget,
        binding: RuntimeResourceBinding,
        environment: RuntimeEnvironmentSettings | Mapping[str, str],
    ) -> None:
        entry = self._require_store_binding_entry(binding.connection.backend_name)
        connection = binding.connection
        if not isinstance(connection, entry.connection_cls):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} expected a store connection for {binding.resource_id!r}; "
                f"got {type(connection).__name__}."
            )
        self.store_binding_wirer()(
            BindingStoreFactoryContext(
                target_name=self.name,
                backend_name=binding.connection.backend_name,
                target=target,
                resource_id=binding.resource_id,
                qualified_class=binding.qualified_class,
                connection=connection,
                environment=coerce_environment(environment),
            )
        )

    def wire_blob_binding_from_binding(
        self,
        *,
        target: RuntimeBackendWireTarget,
        binding: RuntimeResourceBinding,
        environment: RuntimeEnvironmentSettings | Mapping[str, str],
    ) -> None:
        entry = self._require_blob_binding_entry(binding.connection.backend_name)
        connection = binding.connection
        if not isinstance(connection, entry.connection_cls):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} expected a blob connection for {binding.resource_id!r}; "
                f"got {type(connection).__name__}."
            )
        self.blob_binding_wirer()(
            BindingBlobFactoryContext(
                target_name=self.name,
                backend_name=binding.connection.backend_name,
                target=target,
                resource_id=binding.resource_id,
                qualified_class=binding.qualified_class,
                connection=connection,
                environment=coerce_environment(environment),
            )
        )

    def wire_relational_binding_from_binding(
        self,
        *,
        target: RuntimeRelationalTarget,
        binding: RuntimeResourceBinding,
        environment: RuntimeEnvironmentSettings | Mapping[str, str],
    ) -> None:
        entry = self._require_relational_binding_entry(binding.connection.backend_name)
        connection = binding.connection
        if not isinstance(connection, entry.connection_cls):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} expected a relational connection for {binding.resource_id!r}; "
                f"got {type(connection).__name__}."
            )
        self.relational_binding_wirer()(
            BindingRelationalFactoryContext(
                target_name=self.name,
                backend_name=binding.connection.backend_name,
                target=target,
                resource_id=binding.resource_id,
                qualified_class=binding.qualified_class,
                connection=connection,
                environment=coerce_environment(environment),
            )
        )

    def wire_channel_binding_from_binding(
        self,
        *,
        target: RuntimeChannelWireTarget,
        binding: RuntimeResourceBinding,
        environment: RuntimeEnvironmentSettings | Mapping[str, str],
    ) -> None:
        entry = self._require_channel_binding_entry(binding.connection.backend_name)
        connection = binding.connection
        if not isinstance(connection, entry.connection_cls):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} expected a channel connection for {binding.resource_id!r}; "
                f"got {type(connection).__name__}."
            )
        self.channel_binding_wirer()(
            BindingChannelFactoryContext(
                target_name=self.name,
                backend_name=binding.connection.backend_name,
                target=target,
                resource_id=binding.resource_id,
                qualified_class=binding.qualified_class,
                connection=connection,
                environment=coerce_environment(environment),
            )
        )

    def _missing_backend_factory(self, kind: ResourceKind, backend_name: str) -> RuntimeWiringError:
        return RuntimeWiringError(
            "No runtime backend factory registered for "
            f"target {self.name!r} and {kind.value}/{backend_name}."
        )

    def _require_store_local_entry(
        self, backend_name: str
    ) -> LocalStoreBackendFactoryRegistration[Any]:
        entry = self.store_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.STORE, backend_name)
        if isinstance(entry, BindingStoreBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered store backend {backend_name!r} for deploy-managed wiring, "
                "not local planned-resource wiring."
            )
        return entry

    def _require_store_binding_entry(
        self, backend_name: str
    ) -> BindingStoreBackendFactoryRegistration[Any]:
        entry = self.store_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.STORE, backend_name)
        if isinstance(entry, LocalStoreBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered store backend {backend_name!r} for local planned-resource wiring, "
                "not deploy-managed wiring."
            )
        return entry

    def _require_blob_local_entry(
        self, backend_name: str
    ) -> LocalBlobBackendFactoryRegistration[Any]:
        entry = self.blob_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.BLOB, backend_name)
        if isinstance(entry, BindingBlobBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered blob backend {backend_name!r} for deploy-managed wiring, "
                "not local planned-resource wiring."
            )
        return entry

    def _require_blob_binding_entry(
        self, backend_name: str
    ) -> BindingBlobBackendFactoryRegistration[Any]:
        entry = self.blob_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.BLOB, backend_name)
        if isinstance(entry, LocalBlobBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered blob backend {backend_name!r} for local planned-resource wiring, "
                "not deploy-managed wiring."
            )
        return entry

    def _require_relational_local_entry(
        self, backend_name: str
    ) -> LocalRelationalBackendFactoryRegistration[Any]:
        entry = self.relational_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.RELATIONAL, backend_name)
        if isinstance(entry, BindingRelationalBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered relational backend {backend_name!r} for deploy-managed wiring, "
                "not local planned-resource wiring."
            )
        return entry

    def _require_relational_binding_entry(
        self, backend_name: str
    ) -> BindingRelationalBackendFactoryRegistration[Any]:
        entry = self.relational_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.RELATIONAL, backend_name)
        if isinstance(entry, LocalRelationalBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered relational backend {backend_name!r} for local planned-resource wiring, "
                "not deploy-managed wiring."
            )
        return entry

    def _require_channel_local_entry(
        self, backend_name: str
    ) -> LocalChannelBackendFactoryRegistration[Any]:
        entry = self.channel_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.CHANNEL, backend_name)
        if isinstance(entry, BindingChannelBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered channel backend {backend_name!r} for deploy-managed wiring, "
                "not local planned-resource wiring."
            )
        return entry

    def _require_channel_binding_entry(
        self, backend_name: str
    ) -> BindingChannelBackendFactoryRegistration[Any]:
        entry = self.channel_backend_factories.get(backend_name)
        if entry is None:
            raise self._missing_backend_factory(ResourceKind.CHANNEL, backend_name)
        if isinstance(entry, LocalChannelBackendFactoryRegistration):
            raise RuntimeWiringError(
                f"Runtime target {self.name!r} registered channel backend {backend_name!r} for local planned-resource wiring, "
                "not deploy-managed wiring."
            )
        return entry


_TARGETS: dict[str, RuntimeTargetRegistration] = {}
_LOCK = Lock()


def register_runtime_target(target: RuntimeTargetRegistration) -> None:
    """Register or replace a runtime target by name."""
    with _LOCK:
        _TARGETS[target.name] = target


def get_runtime_target(name: str) -> RuntimeTargetRegistration:
    """Return the registered runtime target or raise a config error."""
    _ensure_builtin_targets_loaded()
    _ensure_plugins_loaded()
    target = _TARGETS.get(name)
    if target is None:
        registered = ", ".join(sorted(_TARGETS)) or "(none)"
        raise SkaalConfigError(
            f"No runtime target registered for {name!r}. Registered runtime targets: {registered}."
        )
    return target


def registered_runtime_targets() -> Mapping[str, RuntimeTargetRegistration]:
    """Return a snapshot of every registered runtime target."""
    _ensure_builtin_targets_loaded()
    _ensure_plugins_loaded()
    with _LOCK:
        return dict(_TARGETS)


def _ensure_builtin_targets_loaded() -> None:
    from skaal.runtime.aws.target import register_builtin_runtime_target as register_aws
    from skaal.runtime.gcp.target import register_builtin_runtime_target as register_gcp
    from skaal.runtime.local.target import register_builtin_runtime_target as register_local

    register_local()
    register_aws()
    register_gcp()


def _ensure_plugins_loaded() -> None:
    from skaal.plugins import load_plugins

    load_plugins()


def _reset_for_tests() -> None:
    with _LOCK:
        _TARGETS.clear()


__all__ = [
    "BigQueryRuntimeConfig",
    "BlobAdapterFn",
    "BlobBackendFactoryFn",
    "BlobBindingWiringFn",
    "ChannelAdapterFn",
    "ChannelBackendFactoryFn",
    "ChannelBindingWiringFn",
    "FilesystemBlobRuntimeConfig",
    "InProcessChannelRuntimeConfig",
    "RedisRuntimeConfig",
    "RelationalAdapterFn",
    "RelationalBackendFactoryFn",
    "RelationalBindingWiringFn",
    "RuntimeAdapterFn",
    "RuntimeBackendFactoryFn",
    "RuntimeBindingWiringFn",
    "RuntimeEnvironmentSettings",
    "RuntimeTargetRegistration",
    "SqliteRuntimeConfig",
    "StoreAdapterFn",
    "StoreBackendFactoryFn",
    "StoreBindingWiringFn",
    "get_runtime_target",
    "register_runtime_target",
    "registered_runtime_targets",
]
