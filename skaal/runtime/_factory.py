"""Explicit runtime config and context models for backend factories."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generic, Self, TypeAlias, TypeVar

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from skaal.errors import RuntimeWiringError
from skaal.resources import ResourceKind
from skaal.runtime._types import (
    LocalRuntimeTarget,
    RuntimeBackendWireTarget,
    RuntimeChannelWireTarget,
    RuntimeRelationalTarget,
)
from skaal.runtime.models import (
    BlobConnectionRef,
    ChannelConnectionRef,
    RelationalConnectionRef,
    StoreConnectionRef,
)

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


RuntimeAdapterFn = Callable[["LocalRuntime", "BoundResource", LocalRuntimeTarget | None], None]
StoreAdapterFn = Callable[["LocalRuntime", "BoundResource", RuntimeBackendWireTarget], None]
BlobAdapterFn = Callable[["LocalRuntime", "BoundResource", RuntimeBackendWireTarget], None]
RelationalAdapterFn = Callable[["LocalRuntime", "BoundResource", RuntimeRelationalTarget], None]
ChannelAdapterFn = Callable[["LocalRuntime", "BoundResource", RuntimeChannelWireTarget], None]


class RuntimeSettings(BaseSettings):
    """Common base for explicit runtime settings/config models."""

    model_config = SettingsConfigDict(env_prefix="", extra="forbid", frozen=True)


class LocalRuntimeConfig(RuntimeSettings):
    """Base class for local runtime backend configs parsed from `BoundResource`."""

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        raise NotImplementedError


class RuntimeEnvironmentSettings(RuntimeSettings):
    """Normalized runtime environment values passed into backend factories."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore", frozen=True)

    values: dict[str, str] = Field(default_factory=dict)
    aws_region: str | None = None
    aws_default_region: str | None = None
    google_cloud_project: str | None = None
    gcp_project: str | None = None

    @classmethod
    def from_mapping(cls, env: Mapping[str, str]) -> RuntimeEnvironmentSettings:
        data = dict(env)
        return cls(
            values=data,
            aws_region=data.get("AWS_REGION"),
            aws_default_region=data.get("AWS_DEFAULT_REGION"),
            google_cloud_project=data.get("GOOGLE_CLOUD_PROJECT"),
            gcp_project=data.get("GCP_PROJECT"),
        )

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def require(self, key: str, *, resource_id: str) -> str:
        value = self.get(key)
        if value:
            return value
        raise RuntimeWiringError(
            f"Missing required runtime env var {key!r} for resource {resource_id!r}."
        )

    def resolved_aws_region(self) -> str | None:
        return self.aws_region or self.aws_default_region

    def resolved_gcp_project(self) -> str | None:
        return self.google_cloud_project or self.gcp_project


class SqliteRuntimeConfig(LocalRuntimeConfig):
    """Explicit config for SQLite-backed local runtimes."""

    path: str = "skaal_local.db"

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        return cls(path=_merged_resource_options(resource).get("path", "skaal_local.db"))


class RedisRuntimeConfig(LocalRuntimeConfig):
    """Explicit config for Redis-backed local runtimes."""

    url: str = "redis://localhost:6379/0"

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        return cls(url=_merged_resource_options(resource).get("url", "redis://localhost:6379/0"))


class FilesystemBlobRuntimeConfig(LocalRuntimeConfig):
    """Explicit config for filesystem-backed local blob runtimes."""

    root: str = "./skaal_blob"

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        return cls(root=_merged_resource_options(resource).get("root", "./skaal_blob"))


class BigQueryRuntimeConfig(LocalRuntimeConfig):
    """Explicit config for local BigQuery relational runtimes."""

    project: str | None = None
    dataset: str | None = None
    location: str = "US"

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        options = _merged_resource_options(resource)
        return cls(
            project=options.get("project"),
            dataset=options.get("dataset"),
            location=options.get("location", "US"),
        )


class InProcessChannelRuntimeConfig(LocalRuntimeConfig):
    """Explicit config for the in-process local channel runtime."""

    buffer: int = 1000

    @classmethod
    def from_planned_resource(cls, resource: BoundResource) -> Self:
        buffer = resource.resource.overrides.channel_buffer
        return cls(buffer=1000 if buffer is None else buffer)


def _merged_resource_options(resource: BoundResource) -> dict[str, str]:
    options = dict(resource.resource.overrides.options)
    options.update(resource.options)
    return options


def coerce_environment(
    environment: RuntimeEnvironmentSettings | Mapping[str, str],
) -> RuntimeEnvironmentSettings:
    if isinstance(environment, RuntimeEnvironmentSettings):
        return environment
    return RuntimeEnvironmentSettings.from_mapping(environment)


def target_namespace(target: object) -> str:
    if isinstance(target, type):
        return target.__name__
    return target.__class__.__name__


TLocalConfig = TypeVar("TLocalConfig", bound=LocalRuntimeConfig)
TStoreConnection = TypeVar("TStoreConnection", bound=StoreConnectionRef)
TBlobConnection = TypeVar("TBlobConnection", bound=BlobConnectionRef)
TRelationalConnection = TypeVar("TRelationalConnection", bound=RelationalConnectionRef)
TChannelConnection = TypeVar("TChannelConnection", bound=ChannelConnectionRef)


@dataclass(frozen=True)
class LocalStoreFactoryContext(Generic[TLocalConfig]):
    """Typed context for building one local store backend."""

    target_name: str
    backend_name: str
    target: RuntimeBackendWireTarget
    planned_resource: BoundResource
    config: TLocalConfig
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.STORE)

    @property
    def resource_id(self) -> str:
        return self.planned_resource.resource.id

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class LocalBlobFactoryContext(Generic[TLocalConfig]):
    """Typed context for building one local blob backend."""

    target_name: str
    backend_name: str
    target: RuntimeBackendWireTarget
    planned_resource: BoundResource
    config: TLocalConfig
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.BLOB)

    @property
    def resource_id(self) -> str:
        return self.planned_resource.resource.id

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class LocalRelationalFactoryContext(Generic[TLocalConfig]):
    """Typed context for building one local relational backend."""

    target_name: str
    backend_name: str
    target: RuntimeRelationalTarget
    planned_resource: BoundResource
    config: TLocalConfig
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.RELATIONAL)

    @property
    def resource_id(self) -> str:
        return self.planned_resource.resource.id

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class LocalChannelFactoryContext(Generic[TLocalConfig]):
    """Typed context for building one local channel backend."""

    target_name: str
    backend_name: str
    target: RuntimeChannelWireTarget
    planned_resource: BoundResource
    config: TLocalConfig
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.CHANNEL)

    @property
    def resource_id(self) -> str:
        return self.planned_resource.resource.id

    @property
    def target_namespace(self) -> str:
        return target_namespace(self.target)


@dataclass(frozen=True)
class BindingStoreFactoryContext(Generic[TStoreConnection]):
    """Typed context for wiring one deploy-managed store backend."""

    target_name: str
    backend_name: str
    target: RuntimeBackendWireTarget
    resource_id: str
    qualified_class: str
    connection: TStoreConnection
    environment: RuntimeEnvironmentSettings
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.STORE)

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class BindingBlobFactoryContext(Generic[TBlobConnection]):
    """Typed context for wiring one deploy-managed blob backend."""

    target_name: str
    backend_name: str
    target: RuntimeBackendWireTarget
    resource_id: str
    qualified_class: str
    connection: TBlobConnection
    environment: RuntimeEnvironmentSettings
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.BLOB)

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class BindingRelationalFactoryContext(Generic[TRelationalConnection]):
    """Typed context for wiring one deploy-managed relational backend."""

    target_name: str
    backend_name: str
    target: RuntimeRelationalTarget
    resource_id: str
    qualified_class: str
    connection: TRelationalConnection
    environment: RuntimeEnvironmentSettings
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.RELATIONAL)

    @property
    def target_namespace(self) -> str:
        return self.target.__name__


@dataclass(frozen=True)
class BindingChannelFactoryContext(Generic[TChannelConnection]):
    """Typed context for wiring one deploy-managed channel backend."""

    target_name: str
    backend_name: str
    target: RuntimeChannelWireTarget
    resource_id: str
    qualified_class: str
    connection: TChannelConnection
    environment: RuntimeEnvironmentSettings
    resource_kind: ResourceKind = field(init=False, default=ResourceKind.CHANNEL)

    @property
    def target_namespace(self) -> str:
        return target_namespace(self.target)


@dataclass(frozen=True)
class LocalStoreBackendFactoryRegistration(Generic[TLocalConfig]):
    """One local store backend factory plus its typed config parser."""

    config_cls: type[TLocalConfig]
    factory: Callable[[LocalStoreFactoryContext[TLocalConfig]], Any]

    def build(
        self,
        *,
        target_name: str,
        backend_name: str,
        target: RuntimeBackendWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self.factory(
            LocalStoreFactoryContext(
                target_name=target_name,
                backend_name=backend_name,
                target=target,
                planned_resource=planned_resource,
                config=self.config_cls.from_planned_resource(planned_resource),
            )
        )


@dataclass(frozen=True)
class LocalBlobBackendFactoryRegistration(Generic[TLocalConfig]):
    """One local blob backend factory plus its typed config parser."""

    config_cls: type[TLocalConfig]
    factory: Callable[[LocalBlobFactoryContext[TLocalConfig]], Any]

    def build(
        self,
        *,
        target_name: str,
        backend_name: str,
        target: RuntimeBackendWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self.factory(
            LocalBlobFactoryContext(
                target_name=target_name,
                backend_name=backend_name,
                target=target,
                planned_resource=planned_resource,
                config=self.config_cls.from_planned_resource(planned_resource),
            )
        )


@dataclass(frozen=True)
class LocalRelationalBackendFactoryRegistration(Generic[TLocalConfig]):
    """One local relational backend factory plus its typed config parser."""

    config_cls: type[TLocalConfig]
    factory: Callable[[LocalRelationalFactoryContext[TLocalConfig]], Any]

    def build(
        self,
        *,
        target_name: str,
        backend_name: str,
        target: RuntimeRelationalTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self.factory(
            LocalRelationalFactoryContext(
                target_name=target_name,
                backend_name=backend_name,
                target=target,
                planned_resource=planned_resource,
                config=self.config_cls.from_planned_resource(planned_resource),
            )
        )


@dataclass(frozen=True)
class LocalChannelBackendFactoryRegistration(Generic[TLocalConfig]):
    """One local channel backend factory plus its typed config parser."""

    config_cls: type[TLocalConfig]
    factory: Callable[[LocalChannelFactoryContext[TLocalConfig]], Any]

    def build(
        self,
        *,
        target_name: str,
        backend_name: str,
        target: RuntimeChannelWireTarget,
        planned_resource: BoundResource,
    ) -> Any:
        return self.factory(
            LocalChannelFactoryContext(
                target_name=target_name,
                backend_name=backend_name,
                target=target,
                planned_resource=planned_resource,
                config=self.config_cls.from_planned_resource(planned_resource),
            )
        )


@dataclass(frozen=True)
class BindingStoreBackendFactoryRegistration(Generic[TStoreConnection]):
    """One deploy-managed store backend factory plus its typed connection gate."""

    connection_cls: type[TStoreConnection]
    factory: Callable[[BindingStoreFactoryContext[TStoreConnection]], Any]


@dataclass(frozen=True)
class BindingBlobBackendFactoryRegistration(Generic[TBlobConnection]):
    """One deploy-managed blob backend factory plus its typed connection gate."""

    connection_cls: type[TBlobConnection]
    factory: Callable[[BindingBlobFactoryContext[TBlobConnection]], Any]


@dataclass(frozen=True)
class BindingRelationalBackendFactoryRegistration(Generic[TRelationalConnection]):
    """One deploy-managed relational backend factory plus its typed connection gate."""

    connection_cls: type[TRelationalConnection]
    factory: Callable[[BindingRelationalFactoryContext[TRelationalConnection]], Any]


@dataclass(frozen=True)
class BindingChannelBackendFactoryRegistration(Generic[TChannelConnection]):
    """One deploy-managed channel backend factory plus its typed connection gate."""

    connection_cls: type[TChannelConnection]
    factory: Callable[[BindingChannelFactoryContext[TChannelConnection]], Any]


StoreBindingWiringFn = Callable[[BindingStoreFactoryContext[Any]], None]
BlobBindingWiringFn = Callable[[BindingBlobFactoryContext[Any]], None]
RelationalBindingWiringFn = Callable[[BindingRelationalFactoryContext[Any]], None]
ChannelBindingWiringFn = Callable[[BindingChannelFactoryContext[Any]], None]

StoreBackendFactoryFn: TypeAlias = (
    Callable[[LocalStoreFactoryContext[Any]], Any]
    | Callable[[BindingStoreFactoryContext[Any]], Any]
)
BlobBackendFactoryFn: TypeAlias = (
    Callable[[LocalBlobFactoryContext[Any]], Any] | Callable[[BindingBlobFactoryContext[Any]], Any]
)
RelationalBackendFactoryFn: TypeAlias = (
    Callable[[LocalRelationalFactoryContext[Any]], Any]
    | Callable[[BindingRelationalFactoryContext[Any]], Any]
)
ChannelBackendFactoryFn: TypeAlias = (
    Callable[[LocalChannelFactoryContext[Any]], Any]
    | Callable[[BindingChannelFactoryContext[Any]], Any]
)
RuntimeBackendFactoryFn: TypeAlias = (
    StoreBackendFactoryFn
    | BlobBackendFactoryFn
    | RelationalBackendFactoryFn
    | ChannelBackendFactoryFn
)
RuntimeBindingWiringFn: TypeAlias = (
    StoreBindingWiringFn | BlobBindingWiringFn | RelationalBindingWiringFn | ChannelBindingWiringFn
)


__all__ = [
    "BigQueryRuntimeConfig",
    "BindingBlobBackendFactoryRegistration",
    "BindingBlobFactoryContext",
    "BindingChannelBackendFactoryRegistration",
    "BindingChannelFactoryContext",
    "BindingRelationalBackendFactoryRegistration",
    "BindingRelationalFactoryContext",
    "BindingStoreBackendFactoryRegistration",
    "BindingStoreFactoryContext",
    "BlobAdapterFn",
    "BlobBackendFactoryFn",
    "BlobBindingWiringFn",
    "ChannelAdapterFn",
    "ChannelBackendFactoryFn",
    "ChannelBindingWiringFn",
    "FilesystemBlobRuntimeConfig",
    "InProcessChannelRuntimeConfig",
    "LocalBlobBackendFactoryRegistration",
    "LocalBlobFactoryContext",
    "LocalChannelBackendFactoryRegistration",
    "LocalChannelFactoryContext",
    "LocalRelationalBackendFactoryRegistration",
    "LocalRelationalFactoryContext",
    "LocalRuntimeConfig",
    "LocalStoreBackendFactoryRegistration",
    "LocalStoreFactoryContext",
    "RedisRuntimeConfig",
    "RelationalAdapterFn",
    "RelationalBackendFactoryFn",
    "RelationalBindingWiringFn",
    "RuntimeAdapterFn",
    "RuntimeBackendFactoryFn",
    "RuntimeBindingWiringFn",
    "RuntimeEnvironmentSettings",
    "SqliteRuntimeConfig",
    "StoreAdapterFn",
    "StoreBackendFactoryFn",
    "StoreBindingWiringFn",
    "coerce_environment",
    "target_namespace",
]
