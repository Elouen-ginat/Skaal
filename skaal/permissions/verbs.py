from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_target_to_id(value: object) -> str:
    if isinstance(value, str):
        return value
    inferred = getattr(value, "__skaal_inferred__", None)
    inferred_id = getattr(inferred, "id", None)
    if isinstance(inferred_id, str):
        return inferred_id
    module = getattr(value, "__module__", None)
    qualname = getattr(value, "__qualname__", None)
    if isinstance(module, str) and isinstance(qualname, str):
        return f"{module}:{qualname}"
    raise TypeError(
        "Expected a resource class, `@app.expose()` callable, or canonical resource id; "
        f"got {value!r}."
    )


class PermissionVerb(StrEnum):
    READ = "read"
    WRITE = "write"
    SUBSCRIBE = "subscribe"
    INVOKE = "invoke"
    ADMIN = "admin"


class Permission(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    target: str
    source: Literal["inferred", "explicit"] = "inferred"

    @field_validator("target", mode="before")
    @classmethod
    def _normalize_target(cls, value: object) -> str:
        return _normalize_target_to_id(value)


class PermissionSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    permissions: tuple[Permission, ...] = Field(default_factory=tuple)

    @field_validator("permissions")
    @classmethod
    def _dedup_and_sort(cls, permissions: tuple[Permission, ...]) -> tuple[Permission, ...]:
        unique = sorted(
            set(permissions),
            key=lambda permission: (permission.target, permission.verb.value, permission.source),
        )
        return tuple(unique)

    def with_inferred(self, *new: Permission) -> PermissionSet:
        normalized = tuple(
            permission.model_copy(update={"source": "inferred"}) for permission in new
        )
        return self.model_copy(update={"permissions": (*self.permissions, *normalized)})

    def with_explicit(self, *new: Permission) -> PermissionSet:
        normalized = tuple(
            permission.model_copy(update={"source": "explicit"}) for permission in new
        )
        return self.model_copy(update={"permissions": (*self.permissions, *normalized)})

    def without_inferred_targets(self, *targets: object) -> PermissionSet:
        suppressed = {_normalize_target_to_id(target) for target in targets}
        kept = tuple(
            permission
            for permission in self.permissions
            if permission.source != "inferred" or permission.target not in suppressed
        )
        return self.model_copy(update={"permissions": kept})

    def by_target(self) -> Mapping[str, frozenset[PermissionVerb]]:
        grouped: dict[str, set[PermissionVerb]] = {}
        for permission in self.permissions:
            grouped.setdefault(permission.target, set()).add(permission.verb)
        return {target: frozenset(verbs) for target, verbs in grouped.items()}


__all__ = ["Permission", "PermissionSet", "PermissionVerb"]
