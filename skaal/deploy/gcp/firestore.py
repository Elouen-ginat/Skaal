"""Firestore synth — one `gcp.firestore.Database` per `STORE` resource.

Configuration tunables live in `GcpEnvConfig.firestore`; override them in
the typed `gcp=` config passed to `app.env(...)`.
"""

from __future__ import annotations

from typing import ClassVar

import pulumi_gcp as gcp

from skaal.backends.tokens import Firestore
from skaal.deploy._protocol import (
    SynthContext,
    SynthModule,
    SynthResult,
    SynthSpec,
    WherePreference,
    WhereSpec,
)
from skaal.deploy.gcp._config import GcpConfig
from skaal.deploy.gcp._where import (
    GCP_FIRESTORE_DATABASE,
    WHERE_PRIMARY,
    firestore_console_url,
)
from skaal.resources import ResourceKind


class FirestoreSynth(SynthModule[GcpConfig]):
    """`gcp.firestore.Database` for KV `STORE` resources."""

    SPEC: ClassVar[SynthSpec] = SynthSpec(
        tokens=(Firestore,),
        description="Firestore database for KV stores.",
        where=WhereSpec(
            preferences=(
                WherePreference(
                    kind=ResourceKind.STORE,
                    provider_type=GCP_FIRESTORE_DATABASE,
                    priority=WHERE_PRIMARY,
                ),
            ),
            console_url_resolvers={GCP_FIRESTORE_DATABASE: firestore_console_url},
        ),
    )

    def synthesize(self, ctx: SynthContext[GcpConfig]) -> SynthResult:
        cfg = ctx.config.firestore
        # Prefer the active environment's region so Firestore lives next to
        # Cloud Run; fall back to the configured Firestore default (a
        # multi-region like ``nam5``) only when ``env.region`` is unset.
        # `deletion_policy` / `delete_protection_state` are configurable
        # via `GcpEnvConfig.firestore.*` (defaults `"DELETE"` and
        # `"DELETE_PROTECTION_DISABLED"`). The pulumi-gcp default
        # `"ABANDON"` would silently leak the database on destroy —
        # Firestore database ids are project-global and not adoptable, so
        # an orphan blocks the next deploy with `Error 409: Database
        # already exists`.
        database = gcp.firestore.Database(
            ctx.pulumi_name,
            name=ctx.resource_slug,
            location_id=ctx.env.region or cfg.location_id,
            type=cfg.type_,
            deletion_policy=cfg.deletion_policy,
            delete_protection_state=cfg.delete_protection_state,
        )
        env_key = f"{cfg.env_var_prefix}{ctx.slug_key}"
        return SynthResult(
            resource_id=ctx.resource_id,
            primary=database,
            env_vars={env_key: database.name},
        )


__all__ = ["FirestoreSynth"]
