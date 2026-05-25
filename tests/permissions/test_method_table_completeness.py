from __future__ import annotations

import inspect
from collections.abc import Mapping

from skaal.blob import BlobStore
from skaal.permissions.method_table import BLOB_METHODS, CHANNEL_METHODS, STORE_METHODS
from skaal.storage import Store
from skaal.topic import Topic


def _public_operation_methods(cls: type[object], *, excluded: set[str]) -> set[str]:
    names: set[str] = set()
    for name, value in cls.__dict__.items():
        if name.startswith("_") or name in excluded:
            continue
        if isinstance(value, (classmethod, staticmethod)):
            value = value.__func__
        if inspect.isfunction(value):
            names.add(name)
    return names


def test_store_method_table_covers_public_operation_methods() -> None:
    assert _public_operation_methods(Store, excluded={"wire", "close", "native"}) <= set(
        STORE_METHODS
    )


def test_blob_method_table_covers_public_operation_methods() -> None:
    assert _public_operation_methods(BlobStore, excluded={"wire", "native"}) <= set(BLOB_METHODS)


def test_channel_method_table_covers_public_operation_methods() -> None:
    assert _public_operation_methods(Topic, excluded={"wire", "native"}) <= set(CHANNEL_METHODS)


def test_method_tables_only_use_permission_verbs() -> None:
    for table in (STORE_METHODS, BLOB_METHODS, CHANNEL_METHODS):
        assert isinstance(table, Mapping)
        assert all(permission.value for permission in table.values())
