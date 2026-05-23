from __future__ import annotations

from types import MappingProxyType
from typing import Final

from skaal.inference.model import ResourceKind
from skaal.permissions.verbs import PermissionVerb

STORE_METHODS: Final = MappingProxyType(
    {
        "get": PermissionVerb.READ,
        "list": PermissionVerb.READ,
        "list_page": PermissionVerb.READ,
        "scan": PermissionVerb.READ,
        "scan_page": PermissionVerb.READ,
        "query_index": PermissionVerb.READ,
        "all": PermissionVerb.READ,
        "find": PermissionVerb.READ,
        "set": PermissionVerb.WRITE,
        "delete": PermissionVerb.WRITE,
        "add": PermissionVerb.WRITE,
        "remove": PermissionVerb.WRITE,
        "update": PermissionVerb.WRITE,
    }
)

BLOB_METHODS: Final = MappingProxyType(
    {
        "get_bytes": PermissionVerb.READ,
        "download_file": PermissionVerb.READ,
        "stat": PermissionVerb.READ,
        "exists": PermissionVerb.READ,
        "list": PermissionVerb.READ,
        "list_page": PermissionVerb.READ,
        "put_bytes": PermissionVerb.WRITE,
        "put_file": PermissionVerb.WRITE,
        "delete": PermissionVerb.WRITE,
    }
)

CHANNEL_METHODS: Final = MappingProxyType(
    {
        "send": PermissionVerb.WRITE,
        "receive": PermissionVerb.SUBSCRIBE,
    }
)

UNKNOWN_METHOD_FALLBACK: Final[frozenset[PermissionVerb]] = frozenset(
    {PermissionVerb.READ, PermissionVerb.WRITE}
)

METHOD_TABLES: Final = MappingProxyType(
    {
        ResourceKind.STORE: STORE_METHODS,
        ResourceKind.BLOB: BLOB_METHODS,
        ResourceKind.CHANNEL: CHANNEL_METHODS,
    }
)


__all__ = [
    "BLOB_METHODS",
    "CHANNEL_METHODS",
    "METHOD_TABLES",
    "STORE_METHODS",
    "UNKNOWN_METHOD_FALLBACK",
]
