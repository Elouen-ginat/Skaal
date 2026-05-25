"""`SecretRef`, `SecretProvider`, and the `secret(...)` factory.

Single shared declaration for deferred-value references that flow through
`EnvOverride.options` and `ExternalConfig.dsn` / `.arn` / `.options`
(ADR 043 §3.5, §4.4). Resolved either at bind time (env-shaped values
like a DSN) or at runtime (credentials that should never appear in the
bound plan).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class SecretProvider(StrEnum):
    """The closed set of secret backends `SecretRef` can target."""

    ENV = "env"
    DOTENV = "dotenv"
    PULUMI_CONFIG = "pulumi-config"
    AWS_SECRETS_MANAGER = "aws-secrets-manager"
    GCP_SECRET_MANAGER = "gcp-secret-manager"


class SecretRef(BaseModel):
    """A deploy-time-resolved reference to one secret."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: SecretProvider
    key: str


def secret(provider: SecretProvider | str, key: str) -> SecretRef:
    """Convenience factory for `SecretRef`. Accepts the enum or its string value."""
    resolved = provider if isinstance(provider, SecretProvider) else SecretProvider(provider)
    return SecretRef(provider=resolved, key=key)


__all__ = ["SecretProvider", "SecretRef", "secret"]
