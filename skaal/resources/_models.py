"""Consolidated model definitions for the unified resource graph (ADR 043 §3).

This module is the canonical home for the cross-target data shape that
the inference, binding, deploy, and runtime layers share. It was created
in the Phase 9 deletion-sweep staging step (ADR 043 §8): the class
definitions previously split between `skaal.inference.model` and
`skaal.binding.model` are merged here, and those two modules are now
thin re-export shims kept temporarily so consumer-side imports can be
rewritten in follow-up commits without breaking the tree.

Every model is a frozen pydantic `BaseModel` with ``extra="forbid"``:
unknown keys raise at ``model_validate`` time, mutation after construction
raises at attribute set, and JSON round-trips are byte-stable via
``model_dump_json(by_alias=True)``.

Names used here are the legacy names — `Blueprint`, `BlueprintResource`,
`Plan`, `PlannedResource`, `EnvOverride` — so the staging commit is
import-only and tests continue to compare on the existing repr/class
identity. Renaming to the ADR-043 canonical names (`Resource`,
`BoundResource`, `BoundPlan`) is the next staging step.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from skaal.iam.identity import IdentityOverride
from skaal.permissions.verbs import PermissionSet
from skaal.schedule import Schedule
from skaal.types.compute import ResiliencePolicies
from skaal.types.storage import SecondaryIndex

if TYPE_CHECKING:
    from skaal.deploy.aws._config import AwsEnvConfig
    from skaal.deploy.gcp._config import GcpEnvConfig


# ---------------------------------------------------------------------------
# Inference-side models (was `skaal.inference.model`)
# ---------------------------------------------------------------------------


class ResourceKind(StrEnum):
    """The nine resource shapes the inference layer recognises.

    The list is closed; new kinds require an ADR.
    """

    STORE = "store"
    RELATIONAL = "relational"
    BLOB = "blob"
    CHANNEL = "channel"
    FUNCTION = "function"
    ASGI_SERVICE = "asgi_service"
    SCHEDULE = "schedule"
    JOB = "job"
    SECRET = "secret"


class EdgeKind(StrEnum):
    """The five edge shapes between resources in a `Blueprint`."""

    READS = "reads"
    WRITES = "writes"
    PUBLISHES = "publishes"
    SUBSCRIBES = "subscribes"
    INVOKES = "invokes"


class SourceLocation(BaseModel):
    """Where in the user's source tree a resource was declared."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    module: str
    qualname: str
    file: str
    line: int

    @classmethod
    def from_object(cls, obj: object) -> SourceLocation:
        """Return the location ``obj`` was defined at, or an unknown placeholder."""
        module = getattr(obj, "__module__", "<unknown>") or "<unknown>"
        qualname = getattr(obj, "__qualname__", getattr(obj, "__name__", "<unknown>"))
        try:
            file = inspect.getsourcefile(obj) or "<unknown>"  # type: ignore[arg-type]
        except (TypeError, OSError):
            file = "<unknown>"
        try:
            _, line = inspect.getsourcelines(obj)  # type: ignore[arg-type]
        except (TypeError, OSError):
            line = 0
        return cls(module=module, qualname=qualname, file=file, line=line)

    @property
    def top_package(self) -> str:
        """First dotted segment of `module`.

        Used as the `skaal:app` tag value and as the docker-context
        directory to copy in. Returns the full `module` string when it
        has no dots (top-level scripts, ``__main__``).
        """
        return self.module.partition(".")[0]

    @property
    def bare_name(self) -> str:
        """Last dotted segment of `qualname`.

        For free functions and top-level classes this is identical to
        `qualname`; for nested classes (`Outer.Inner`) it is the
        innermost name. Used as the HTTP route name and the on-disk
        artefact slug prefix.
        """
        return self.qualname.rpartition(".")[-1]


class SchemaRef(BaseModel):
    """Reference to the pydantic / SQLModel schema backing a resource."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_qualname: str
    fingerprint: str

    @classmethod
    def from_class(cls, target: object) -> SchemaRef | None:
        """Build a `SchemaRef` from a pydantic-shaped class, or return ``None``."""
        if not isinstance(target, type):
            return None
        schema_fn = getattr(target, "model_json_schema", None)
        if not callable(schema_fn):
            return None
        try:
            schema = schema_fn()
        except Exception:
            return None
        canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        return cls(model_qualname=target.__qualname__, fingerprint=fingerprint)


class Overrides(BaseModel):
    """The full set of declaration-site knobs (ADR 028 §6.5)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: str | None = None
    region: str | None = None
    memory_mb: int | None = None
    timeout_s: float | None = None
    min_concurrency: int | None = None
    max_concurrency: int | None = None
    external: bool = False
    external_name: str | None = None
    options: dict[str, str] = {}
    resilience: ResiliencePolicies | None = None
    trigger: Schedule | None = None
    schedule_timezone: str | None = None
    channel_buffer: int | None = None
    identity: str | None = None
    permissions: PermissionSet = Field(default_factory=PermissionSet)


class Edge(BaseModel):
    """A directed edge between two resources in a `Blueprint`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    target_id: str
    kind: EdgeKind


class BlueprintResource(BaseModel):
    """A single resource discovered by walking an `App`.

    The ``id`` is the canonical ``<module>:<qualname>`` form used in
    ``[env.<name>.overrides]`` blocks of ``skaal.toml`` (ADR 028 §6.5).
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
        populate_by_name=True,
    )

    id: str
    kind: ResourceKind
    source: SourceLocation
    schema_: SchemaRef | None = Field(default=None, alias="schema")
    indexes: tuple[SecondaryIndex, ...] = ()
    overrides: Overrides = Overrides()

    @staticmethod
    def id_for(obj: object) -> str:
        """Compute the canonical ``<module>:<qualname>`` identifier for ``obj``."""
        module = getattr(obj, "__module__", "<unknown>") or "<unknown>"
        qualname = getattr(obj, "__qualname__", getattr(obj, "__name__", repr(obj)))
        return f"{module}:{qualname}"


class Blueprint(BaseModel):
    """The deterministic, environment-independent output of the inference walk."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    app: str
    project: str = ""
    resources: tuple[BlueprintResource, ...] = ()
    edges: tuple[Edge, ...] = ()
    fingerprint: str = ""

    def with_fingerprint(self, fingerprint: str) -> Blueprint:
        """Return a copy of this plan with ``fingerprint`` filled in."""
        return self.model_copy(update={"fingerprint": fingerprint})


def _canonical_payload(plan: Blueprint) -> bytes:
    """Return the byte-stable JSON form of a plan, excluding its fingerprint."""
    data = plan.model_dump(mode="json", by_alias=True, exclude={"fingerprint"})
    data["resources"] = sorted(data["resources"], key=lambda r: (r["kind"], r["id"]))
    data["edges"] = sorted(data["edges"], key=lambda e: (e["source_id"], e["target_id"], e["kind"]))
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _canonical_resource_payload(res: BlueprintResource) -> bytes:
    """Byte-stable JSON form of a single resource."""
    data: dict[str, Any] = res.model_dump(mode="json", by_alias=True)
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ---------------------------------------------------------------------------
# Binding-side models (was `skaal.binding.model`)
# ---------------------------------------------------------------------------


class Target(StrEnum):
    """The deployment platform an `Environment` targets (ADR 028 §6.3)."""

    LOCAL = "local"
    AWS = "aws"
    GCP = "gcp"


class LocalEnvConfig(BaseModel):
    """Local-runtime knobs (ADR 043 §4.2). Kept for shape symmetry with the
    cloud env configs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8000


def _default_aws_env_config() -> AwsEnvConfig:
    from skaal.deploy.aws._config import AwsEnvConfig as _AwsEnvConfig

    return _AwsEnvConfig()


def _default_gcp_env_config() -> GcpEnvConfig:
    from skaal.deploy.gcp._config import GcpEnvConfig as _GcpEnvConfig

    return _GcpEnvConfig()


class EnvOverride(BaseModel):
    """An entry in ``[env.<name>.overrides]`` for a single un-pinned resource."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: str
    region: str | None = None
    options: dict[str, str] = {}


class Environment(BaseModel):
    """One deployment environment (ADR 028 §6.3, ADR 043 §4).

    Instantiated in Python next to the App via `app.env("name", **kwargs)`.
    Every typed sub-model (`AwsEnvConfig`, `GcpEnvConfig`, `LocalEnvConfig`)
    is reachable via attribute access; IDE autocomplete and type-checking
    work end to end.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    name: str
    target: Target
    project: str = ""
    region: str | None = None
    account_id: str | None = None
    overrides: dict[str, EnvOverride] = {}
    identities: dict[str, IdentityOverride] = {}
    aws: AwsEnvConfig = Field(default_factory=_default_aws_env_config)
    gcp: GcpEnvConfig = Field(default_factory=_default_gcp_env_config)
    local: LocalEnvConfig = Field(default_factory=LocalEnvConfig)

    @model_validator(mode="after")
    def _require_project_for_cloud_targets(self) -> Environment:
        if self.target is not Target.LOCAL and not self.project:
            raise ValueError(
                f"Environment {self.name!r} targets {self.target.value!r} — "
                "a non-empty `project` is required (ADR 043 Decision 2). "
                "Set it via app.env(name, project='...', ...) or pass "
                "`project=` to Environment(...)."
            )
        return self

    def with_(self, **changes: Any) -> Environment:
        """Return a copy of this `Environment` with the supplied fields replaced.

        Lets a base env be reused across several declared envs:

            base = Environment(name="base", target=Target.AWS, project="acme",
                               region="us-east-1")
            app.envs["prod"] = base.with_(name="prod", project="acme-prod")
            app.envs["dev"]  = base.with_(name="dev",  project="acme-dev")
        """
        return self.model_copy(update=changes)


class LockEntry(BaseModel):
    """One pin in `skaal.lock`, keyed by `(env_name, resource_id)`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: str
    region: str | None = None
    pinned_at: datetime
    pinned_by: str | None = None
    fingerprint: str | None = None


class LockFile(BaseModel):
    """The full pin-on-first-deploy state (ADR 028 §6.10)."""

    model_config = ConfigDict(extra="forbid")

    version: int = 1
    entries: dict[tuple[str, str], LockEntry] = {}

    @classmethod
    def load(cls, path: Path) -> LockFile:
        """Load `skaal.lock` from disk, or return an empty lock file."""
        from skaal.binding.lock import load_lock

        return load_lock(path)

    def save(self, path: Path) -> None:
        """Persist this lock file to disk."""
        from skaal.binding.lock import write_lock

        write_lock(path, self)


class PlannedResource(BaseModel):
    """A `BlueprintResource` bound to exactly one concrete backend.

    ``options`` is enriched at bind time with env-derived values that the
    runtime adapter needs (e.g. BigQuery project/dataset/location for the
    local BQ runtime); the deploy synth otherwise reads its config off
    `ctx.config.<section>` from the env's typed sub-model.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    inferred: BlueprintResource
    backend: str
    region: str | None = None
    options: dict[str, str] = {}
    pinned: bool
    external: bool = False
    external_name: str | None = None


class Plan(BaseModel):
    """The deterministic output of ``bind(plan, env, lock)``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    app: str
    project: str = ""
    environment: str
    resources: tuple[PlannedResource, ...] = ()
    edges: tuple[Edge, ...] = ()
    app_fingerprint: str = ""
    bound_fingerprint: str = ""
