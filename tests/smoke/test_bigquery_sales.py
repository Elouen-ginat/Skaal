"""ADR 028 §12 criterion 6 — `Table[BigQuery]` resolves a real client.

Implements ADR 035 Decision 3: a maintainer-run smoke gated on
`SKAAL_RUN_BIGQUERY_SMOKE=1` and `GOOGLE_APPLICATION_CREDENTIALS`. The flow
imports the `examples/bigquery_sales/` example, asserts `Sale.native()`
returns the typed `google.cloud.bigquery.Client` promised by the public
surface, and opportunistically exercises `top_skus()` when the example
exports it.

The example itself is the §7.1 leftover blocked on the grouped
`skaal.backends.tokens` package being available; until that ships the import
fails and the test skips with a clear reason. Once the token lands the test
starts exercising the live path automatically.
"""

from __future__ import annotations

import importlib

import pytest

from skaal.binding import LockFile
from skaal.binding._probe import resolve_gcp_project
from skaal.runtime import LocalRuntime
from tests.smoke.conftest import requires_bigquery_gate


def test_bigquery_native_returns_real_client() -> None:
    """`await Sale.native()` resolves to `google.cloud.bigquery.Client`."""
    requires_bigquery_gate()

    try:
        importlib.import_module("skaal.backends.tokens")
    except ModuleNotFoundError as exc:
        pytest.skip(
            "`skaal.backends.tokens` not yet registered — the BigQuery "
            f"backend token is a Phase 7 §7.1 leftover ({exc})."
        )

    try:
        example = importlib.import_module("examples.bigquery_sales.app")
    except ModuleNotFoundError as exc:
        pytest.skip(
            "`examples/bigquery_sales/` not present — the example is the "
            f"§7.1 leftover that pairs with the BigQuery token ({exc})."
        )

    bigquery = pytest.importorskip(
        "google.cloud.bigquery",
        reason="`google-cloud-bigquery` required to assert the native client type.",
    )

    sales = getattr(example, "Sale", None)
    assert sales is not None, "examples.bigquery_sales.app must expose a `Sale` table."
    app = getattr(example, "app", None)
    assert app is not None, "examples.bigquery_sales.app must expose an `app` instance."
    local_env = app.envs["local"]
    project_override = resolve_gcp_project(None)
    if project_override is not None:
        local_env = local_env.with_(project=project_override)

    import asyncio

    bound = app.plan(local_env, lock=LockFile())
    runtime = LocalRuntime.from_bound_plan(bound, app)

    async def _run_probe() -> tuple[object, dict[str, object] | None]:
        for startup in runtime.startup_hooks:
            await startup()
        try:
            client = await sales.native()
            top_skus = getattr(example, "top_skus", None)
            payload: dict[str, object] | None = None
            if top_skus is not None and getattr(sales.metadata, "schema", None):
                result = await top_skus()
                payload = result if isinstance(result, dict) else None
            return client, payload
        finally:
            await runtime.shutdown()

    client, payload = asyncio.run(_run_probe())
    assert isinstance(client, bigquery.Client), (
        f"Sales.native() returned {type(client).__name__}, "
        "expected google.cloud.bigquery.Client (ADR 028 §12 criterion 6)."
    )

    top_skus = getattr(example, "top_skus", None)
    if top_skus is not None and getattr(sales.metadata, "schema", None):
        assert isinstance(payload, dict), f"top_skus() must return a dict, got {type(payload)!r}."
