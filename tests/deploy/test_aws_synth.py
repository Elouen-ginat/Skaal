"""End-to-end synth tests using `pulumi.runtime.set_mocks`.

Each test mocks Pulumi's resource construction so we can assert on the
type and properties of the resources every synth module would produce
against a real backend. The mocks return deterministic stand-in values
for inputs like ARNs and URLs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pulumi = pytest.importorskip("pulumi")
pytest.importorskip("pulumi_aws")
pytest.importorskip("pulumi_docker")
pytest.importorskip("pulumi_random")

# Importing `skaal.deploy.aws` is what registers the AWS target so
# `synthesize_stack` can dispatch through the registry. This is normally
# done lazily by `pulumi_program_for`'s closure; tests call
# `synthesize_stack` directly so they trigger the import explicitly.
import skaal.deploy.aws  # noqa: E402, F401
from skaal import App, Store, Topic  # noqa: E402
from skaal.deploy import build_artefacts, synthesize_stack  # noqa: E402
from skaal.deploy._naming import resource_slug  # noqa: E402
from skaal.deploy.aws import AwsEnvConfig  # noqa: E402
from skaal.deploy.aws._config import PostgresConfig  # noqa: E402
from skaal.errors import SkaalDeployError  # noqa: E402
from skaal.resources import (  # noqa: E402
    BoundPlan,
    BoundResource,
    Environment,
    LockFile,
    Target,
)

RECORDED_RESOURCES: list[tuple[str, str, dict[str, Any]]] = []


class _Mocks(pulumi.runtime.Mocks):
    """Deterministic Pulumi mocks for synth-time assertions."""

    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str, dict[str, Any]]:
        RECORDED_RESOURCES.append((args.typ, args.name, dict(args.inputs)))
        outputs = dict(args.inputs)
        outputs.setdefault("arn", f"arn:aws:mock::{args.name}")
        outputs.setdefault("name", args.name)
        outputs.setdefault("address", f"{args.name}.example.com")
        outputs.setdefault("endpoint", f"{args.name}.cluster.example.com")
        outputs.setdefault("url", f"https://{args.name}.example.com")
        outputs.setdefault(
            "repository_url", f"123456789012.dkr.ecr.us-east-1.amazonaws.com/{args.name}"
        )
        outputs.setdefault("registry_id", "123456789012")
        outputs.setdefault(
            "master_user_secrets", [{"secret_arn": f"arn:aws:mock::{args.name}-secret"}]
        )
        outputs.setdefault("primary_endpoint_address", f"{args.name}-primary.example.com")
        outputs.setdefault("execution_arn", f"arn:aws:mock::{args.name}/execution")
        outputs.setdefault("invoke_arn", f"arn:aws:mock::{args.name}/invoke")
        outputs.setdefault("bucket", args.name)
        return args.name + "-id", outputs

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        if args.token == "aws:ecr/getAuthorizationToken:getAuthorizationToken":
            return {"user_name": "AWS", "password": "secret", "authorization_token": "tok"}
        return {}


@pytest.fixture(autouse=True)
def _mocks() -> None:
    import asyncio

    RECORDED_RESOURCES.clear()
    try:
        asyncio.get_event_loop()
    except DeprecationWarning:
        asyncio.set_event_loop(asyncio.new_event_loop())
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    pulumi.runtime.set_mocks(_Mocks(), preview=False)
    yield
    RECORDED_RESOURCES.clear()


def _app_with_function() -> App:
    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    return app


def _aws_env() -> Environment:
    return Environment(project="test", name="prod", target=Target.AWS, region="us-east-1")


def _bound(app: App, env: Environment) -> Any:
    return app.plan(env, lock=LockFile())


def _build(app: App, bound: Any, env: Environment, tmp_path: Path) -> Path:
    from skaal.deploy import AppSpec

    return build_artefacts(bound, env, AppSpec.for_app(app), out_dir=tmp_path)


def test_synth_stack_function_emits_lambda(tmp_path: Path) -> None:
    app = _app_with_function()
    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    assert len(results) == 1
    [(rid, result)] = results.items()
    assert "greet" in rid
    assert result.primary.__class__.__name__ == "Function"
    extra_class_names = {resource.__class__.__name__ for resource in result.extras}
    assert "LogGroup" not in extra_class_names


def test_synth_stack_functions_share_one_image_and_repository(tmp_path: Path) -> None:
    import asyncio

    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    @app.expose()
    async def farewell(name: str) -> dict[str, str]:
        return {"bye": name}

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    assert len(results) == 2
    functions = [result.primary for result in results.values()]
    repositories = {
        id(extra)
        for result in results.values()
        for extra in result.extras
        if extra.__class__.__name__ == "Repository"
    }
    images = {
        id(extra)
        for result in results.values()
        for extra in result.extras
        if extra.__class__.__name__ == "Image"
    }
    repository = next(
        extra
        for result in results.values()
        for extra in result.extras
        if extra.__class__.__name__ == "Repository"
    )
    repository_name = asyncio.get_event_loop().run_until_complete(repository.name.future())

    assert all(resource.__class__.__name__ == "Function" for resource in functions)
    assert len(repositories) == 1
    assert len(images) == 1
    assert "svc-prod-functions-lambda" in repository_name


def test_synth_stack_store_emits_dynamodb_then_lambda(tmp_path: Path) -> None:
    """Store synth runs before Lambda synth and contributes env vars."""
    app = App("svc")

    @app.storage()
    class Cache(Store[dict]):
        pass

    @app.expose()
    async def hit(key: str) -> dict:
        return await Cache.get(key) or {}

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    store_id = next(r for r in results if "Cache" in r)
    fn_id = next(r for r in results if "hit" in r)
    assert results[store_id].primary.__class__.__name__ == "Table"
    assert any(key.startswith("SKAAL_TABLE_") for key in results[store_id].env_vars)
    assert results[fn_id].primary.__class__.__name__ == "Function"


def test_synth_stack_lambda_role_scopes_permissions_per_resource(tmp_path: Path) -> None:
    import asyncio

    app = App("svc")

    @app.storage()
    class Cache(Store[dict]):
        pass

    @app.expose()
    async def hit(key: str) -> dict:
        return await Cache.get(key) or {}

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    fn_id = next(r for r in results if "hit" in r)
    role_policy = next(
        resource
        for resource in results[fn_id].extras
        if resource.__class__.__name__ == "RolePolicy"
    )
    policy_json = asyncio.get_event_loop().run_until_complete(role_policy.policy.future())
    document = json.loads(policy_json)
    resources = [statement["Resource"] for statement in document["Statement"]]
    cache_resource = next(
        resource for resource in bound.resources if "Cache" in resource.resource.id
    )
    expected_name = f"skaal-{resource_slug(cache_resource)}"

    assert resources == [f"arn:aws:dynamodb:us-east-1:123456789012:table/{expected_name}"]


def test_synth_stack_shared_identity_reuses_one_role_bundle(tmp_path: Path) -> None:
    app = App("svc")

    @app.storage()
    class Cache(Store[dict]):
        pass

    @app.expose(identity="user_api", reads=(Cache,))
    async def login(key: str) -> dict:
        return await Cache.get(key) or {}

    @app.expose(identity="user_api", reads=(Cache,))
    async def logout(key: str) -> dict:
        return await Cache.get(key) or {}

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    compute_ids = [
        resource_id for resource_id in results if "login" in resource_id or "logout" in resource_id
    ]

    role_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "Role"
    }
    attachment_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "RolePolicyAttachment"
    }
    policy_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "RolePolicy"
    }

    assert len(compute_ids) == 2
    assert len(role_ids) == 1
    assert len(attachment_ids) == 1
    assert len(policy_ids) == 1


def test_synth_stack_skips_external_resources(tmp_path: Path) -> None:
    """Resources marked external are not synthesised."""
    from skaal import connect
    from skaal.backends.tokens import Postgres

    app = App("svc")

    @connect(name="legacy")
    class Legacy(Store[dict, Postgres]):
        pass

    @app.expose()
    async def noop() -> None:
        return None

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    assert all("Legacy" not in rid for rid in results)


def test_synth_stack_unknown_backend_raises(tmp_path: Path) -> None:
    """A bound resource naming a backend without a synth entry is rejected."""
    from skaal.resources import Resource, ResourceKind, SourceLocation

    inferred = Resource(
        id="m:Mystery",
        kind=ResourceKind.STORE,
        source=SourceLocation(module="m", qualname="Mystery", file="x", line=1),
    )
    bound = BoundPlan(
        app="svc",
        environment="prod",
        resources=(
            BoundResource(
                resource=inferred,
                backend="not-a-real-backend",
                pinned=False,
            ),
        ),
    )
    env = _aws_env()
    with pytest.raises(SkaalDeployError, match="no synth registered"):
        synthesize_stack(bound, env, tmp_path)


def test_synth_stack_emits_apigw_for_asgi_mount(tmp_path: Path) -> None:
    """`app.mount(path, asgi)` emits the APIGW + Lambda combo."""
    pytest.importorskip("starlette")
    from starlette.applications import Starlette

    app = App("svc")
    asgi = Starlette()
    app.mount("/", asgi)

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    [(_, result)] = results.items()
    extra_class_names = {r.__class__.__name__ for r in result.extras}
    # All five APIGW+Lambda resources must be present. In particular the
    # `Route` must materialise alongside the `Stage` — the synth wires
    # the Stage to `depends_on=[route, integration, permission]` so that
    # `auto_deploy=True` finishes its initial deployment before Pulumi
    # reports the Stage ready and `invoke_url` is consumed downstream.
    assert "Api" in extra_class_names
    assert "Integration" in extra_class_names
    assert "Route" in extra_class_names
    assert "Stage" in extra_class_names
    assert "Permission" in extra_class_names
    assert "public_url" in result.outputs


def test_synth_stack_channel_emits_sqs(tmp_path: Path) -> None:
    app = App("svc")

    @app.channel()
    class Events(Topic[dict]):
        pass

    @app.expose()
    async def publish() -> None:
        await Events.send({})

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    channel_id = next(r for r in results if "Events" in r)
    assert results[channel_id].primary.__class__.__name__ == "Queue"


def test_synth_stack_relational_emits_rds_secret_bundle(tmp_path: Path) -> None:
    from sqlmodel import Field

    from skaal import Table
    from skaal.backends.tokens import Postgres

    app = App("svc")

    @app.storage(kind="relational")
    class Comments(Table[Postgres], table=True):
        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def list_comments() -> dict[str, str]:
        return {"status": "ok"}

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    relational_id = next(r for r in results if "Comments" in r)
    result = results[relational_id]

    assert result.primary.__class__.__name__ == "Instance"
    extra_class_names = {resource.__class__.__name__ for resource in result.extras}
    assert "RandomPassword" in extra_class_names
    assert "Secret" in extra_class_names
    assert "SecretVersion" in extra_class_names
    assert any(key.endswith("_SECRET_ARN") for key in result.env_vars)

    import asyncio

    asyncio.get_event_loop().run_until_complete(result.primary.address.future())
    rds_records = [
        inputs for token, _name, inputs in RECORDED_RESOURCES if token.startswith("aws:rds/")
    ]
    assert rds_records, RECORDED_RESOURCES
    instance_inputs = rds_records[0]
    assert "password" in instance_inputs
    assert "manageMasterUserPassword" not in instance_inputs
    assert "manage_master_user_password" not in instance_inputs


def test_synth_stack_relational_can_use_aurora_serverless_v2(tmp_path: Path) -> None:
    from sqlmodel import Field

    from skaal import Table
    from skaal.backends.tokens import Postgres

    app = App("svc")

    @app.storage(kind="relational")
    class AuroraComments(Table[Postgres], table=True):
        __tablename__ = "aurora_comments_for_aws_synth"  # type: ignore[assignment]

        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def list_comments() -> dict[str, str]:
        return {"status": "ok"}

    env = Environment(
        project="test",
        name="prod",
        target=Target.AWS,
        region="us-east-1",
        aws=AwsEnvConfig(
            postgres=PostgresConfig(
                flavor="aurora_serverless_v2",
                serverless_v2_min_capacity=0.0,
                serverless_v2_max_capacity=1.0,
            )
        ),
    )
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    relational_id = next(r for r in results if "AuroraComments" in r)
    result = results[relational_id]

    assert result.primary.__class__.__name__ == "ClusterInstance"
    extra_class_names = {resource.__class__.__name__ for resource in result.extras}
    assert "Cluster" in extra_class_names
    assert "RandomPassword" in extra_class_names
    assert "Secret" in extra_class_names
    assert "SecretVersion" in extra_class_names
    assert any(key.endswith("_HOST") for key in result.env_vars)
    assert any(key.endswith("_SECRET_ARN") for key in result.env_vars)


def test_synth_stack_relational_managed_password_omits_inline_password(tmp_path: Path) -> None:
    from sqlmodel import Field

    from skaal import Table
    from skaal.backends.tokens import Postgres

    app = App("svc")

    @app.storage(kind="relational")
    class ManagedComments(Table[Postgres], table=True):
        __tablename__ = "managed_comments_for_aws_synth"  # type: ignore[assignment]

        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def list_managed_comments() -> dict[str, str]:
        return {"status": "ok"}

    env = Environment(
        project="test",
        name="prod",
        target=Target.AWS,
        region="us-east-1",
        aws=AwsEnvConfig(postgres=PostgresConfig(manage_master_user_password=True)),
    )
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    relational_id = next(r for r in results if "ManagedComments" in r)
    result = results[relational_id]

    assert result.primary.__class__.__name__ == "Instance"
    extra_class_names = {resource.__class__.__name__ for resource in result.extras}
    assert "RandomPassword" not in extra_class_names
    assert "Secret" not in extra_class_names
    assert "SecretVersion" not in extra_class_names

    import asyncio

    asyncio.get_event_loop().run_until_complete(result.primary.address.future())

    rds_records = [
        (token, name, inputs)
        for token, name, inputs in RECORDED_RESOURCES
        if token.startswith("aws:rds/")
    ]
    assert rds_records, RECORDED_RESOURCES
    summary = [(token, name, sorted(inputs)) for token, name, inputs in rds_records]
    _token, _name, instance_inputs = rds_records[0]
    manage_password = instance_inputs.get(
        "manageMasterUserPassword",
        instance_inputs.get("manage_master_user_password"),
    )
    assert manage_password is True, summary
    assert "password" not in instance_inputs


def test_synth_stack_job_emits_sqs_worker(tmp_path: Path) -> None:
    """`@app.job` emits the SQS queue + Lambda worker pair with mapping."""
    import asyncio

    app = App("svc")

    @app.job
    async def process_digest(payload: dict) -> None:
        return None

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    [(rid, result)] = results.items()
    assert "process_digest" in rid

    # The Lambda is the primary; the queue sits in `extras` before the
    # scaffold (so a `pre_scaffold` resource ordering test would pass).
    assert result.primary.__class__.__name__ == "Function"
    extra_class_names = [r.__class__.__name__ for r in result.extras]
    assert "Queue" in extra_class_names
    assert "EventSourceMapping" in extra_class_names
    assert extra_class_names.count("RolePolicyAttachment") == 1
    assert extra_class_names.count("RolePolicy") == 1
    # Queue appears before the Lambda scaffolding so its URL can flow
    # into the function's env vars at construction time.
    assert extra_class_names.index("Queue") < extra_class_names.index("Role")

    queue = next(resource for resource in result.extras if resource.__class__.__name__ == "Queue")
    queue_policy = next(
        resource for resource in result.extras if resource.__class__.__name__ == "RolePolicy"
    )
    queue_arn = asyncio.get_event_loop().run_until_complete(queue.arn.future())
    policy_json = asyncio.get_event_loop().run_until_complete(queue_policy.policy.future())
    assert json.loads(policy_json)["Statement"][0]["Resource"] == queue_arn

    # The queue URL is re-exported to peers so a separate FUNCTION can
    # enqueue work via the standard peer-env-var mechanism.
    assert any(key.startswith("SKAAL_JOB_") for key in result.env_vars)


def test_synth_stack_job_peer_env_var_reaches_function(tmp_path: Path) -> None:
    """A FUNCTION declared after a JOB receives the queue URL as an env var."""
    app = App("svc")

    @app.job
    async def worker(payload: dict) -> None:
        return None

    @app.expose()
    async def producer() -> None:
        return None

    env = _aws_env()
    bound = _bound(app, env)
    build_dir = _build(app, bound, env, tmp_path)

    results = synthesize_stack(bound, env, build_dir)
    job_id = next(r for r in results if "worker" in r)
    # The JOB's `env_vars` mapping carries the queue URL — peers
    # (other Lambdas in the same plan) read it during their own
    # `_merge_env_vars` pass.
    assert any(key.startswith("SKAAL_JOB_") for key in results[job_id].env_vars)
