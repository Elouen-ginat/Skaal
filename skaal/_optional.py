"""Centralized helpers for optional-extra imports.

Skaal ships most of its third-party dependencies as optional extras
(`skaal[redis]`, `skaal[aws]`, `skaal[deploy]`, ...). Subsystems that
need an extra-only module import it through `optional_import` so a
missing extra raises a single, friendly `MissingExtraError` naming the
exact `pip install 'skaal[...]'` to run, instead of a bare `ImportError`
from deep inside an unrelated stack frame.

The companion `require_extra` decorator in `skaal.errors` validates a
set of modules without returning them — use it on entry points where
the body would re-import anyway. `optional_import` is the preferred
helper everywhere else: it does the import once and returns the module.
"""

from __future__ import annotations

from enum import StrEnum
from importlib import import_module
from types import ModuleType

from skaal.errors import MissingExtraError


class SkaalExtra(StrEnum):
    """One optional dependency key from `[project.optional-dependencies]`."""

    CLI = "cli"
    DOTENV = "dotenv"
    SERVE = "serve"
    RUNTIME = "runtime"
    MIGRATE = "migrate"
    RELATIONAL = "relational"
    SQLITE = "sqlite"
    REDIS = "redis"
    POSTGRES = "postgres"
    DYNAMODB = "dynamodb"
    FIRESTORE = "firestore"
    BIGQUERY = "bigquery"
    PUBSUB = "pubsub"
    BLOB_S3 = "blob-s3"
    BLOB_GCS = "blob-gcs"
    BLOB_FILE = "blob-file"
    LOCAL = "local"
    DEPLOY = "deploy"
    AWS = "aws"
    AWS_DEPLOY = "aws-deploy"
    GCP = "gcp"
    GCP_DEPLOY = "gcp-deploy"
    FASTAPI = "fastapi"
    DASH = "dash"
    EXAMPLES = "examples"
    SECRETS_AWS = "secrets-aws"
    SECRETS_GCP = "secrets-gcp"


def optional_import(
    module: str,
    *,
    extra: SkaalExtra,
    feature: str | None = None,
) -> ModuleType:
    """Import `module` or raise `MissingExtraError` naming the missing extra.

    Args:
        module: Fully-qualified dotted module path (e.g. `"redis.asyncio"`).
        extra: Skaal extra that supplies the dependency.
        feature: Optional human-readable label used in the error message;
            defaults to `module`.

    Returns:
        The imported module object.

    Raises:
        MissingExtraError: If `module` cannot be imported.
    """
    try:
        return import_module(module)
    except ImportError as exc:
        label = feature or module
        raise MissingExtraError(
            f"{label} requires the {extra.value!r} extra. "
            f"Install it with `pip install 'skaal[{extra.value}]'`."
        ) from exc


__all__ = ["SkaalExtra", "optional_import"]
