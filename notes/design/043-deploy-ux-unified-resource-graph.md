# ADR 043 — Deploy UX overhaul + unified resource graph

- **Status:** proposed
- **Date:** 2026-05-23
- **Related:** ADR 028 (redesign), ADR 031 (binding), ADR 032 (runtime/deploy on `BoundPlan`), ADR 038 (Lambda cold-start wiring), ADR 041 (runtime target registry), ADR 042 (GCP deploy + runtime)
- **Supersedes execution detail in:** ADR 032 §4 and ADR 042 §3 (this ADR rewrites the deploy/runtime contract on top of an auto-inferred permission model and a unified `Environment.project` field)

---

## Context

`skaal deploy` is the second-most-load-bearing verb in the redesign (after `skaal run`). Phases 4 (AWS) and 8 (GCP) wired it end-to-end against `BoundPlan`, but the non-regression smoke suite has surfaced five classes of friction that block "drop the file in, run `skaal deploy`, it works":

### Problem 1 — IAM is coarse and requires manual declaration

- **AWS** attaches AWS-managed full-access policies (`AmazonDynamoDBFullAccess`, `AmazonS3FullAccess`, `AmazonRDSDataFullAccess`, `AmazonElastiCacheFullAccess`, `AmazonSQSFullAccess`, `SecretsManagerReadWrite`) to every Lambda role — see [`IamConfig._DEFAULT_POLICIES`](../../skaal/deploy/aws/_config.py#L48-L56). Every Lambda gets every storage permission the *plan* uses, not the permissions the *function actually calls*.
- **GCP** attaches project-wide roles (`roles/datastore.user`, `roles/storage.objectAdmin`, `roles/pubsub.publisher`, `roles/cloudsql.client`, `roles/bigquery.dataEditor`, `roles/secretmanager.secretAccessor`) — see [`IamConfig.storage_roles`](../../skaal/deploy/gcp/_config.py#L52-L59). Same coarse-grained shape.
- The role-aggregation logic is reimplemented twice — [`LambdaSynth._policy_keys_for_plan`](../../skaal/deploy/aws/_lambda.py#L305-L315) and [`CloudRunSynth._storage_backend_names`](../../skaal/deploy/gcp/_cloud_run.py#L370-L378) — with different tie-breakers.
- There is no mechanism to *narrow* a permission to "this function only reads `Sessions`, never writes". The shape of `BlueprintResource.overrides` has no slot for permission edges.
- After commit `c5db06e` the GCP default is to run handlers as the project's default Compute service account — broader than the AWS per-Lambda role and harder to audit.

### Problem 2 — API / service enablement leaks into the CLI

- The GCP API-enablement code lives in [`skaal/cli/deploy_cmd.py:55-498`](../../skaal/cli/deploy_cmd.py#L55-L498). It hardcodes a switch on `ResourceKind` to derive required services. AWS has nothing equivalent.
- Backends do not declare their own API requirements. A plugin-contributed backend cannot tell Skaal "I need `bigtable.googleapis.com`".
- Service Usage `batchEnable` uses a 180 s timeout — the LRO sometimes runs longer; tests fail with `DeadlineExceeded` while enablement is still in progress.
- The `gcloud auth configure-docker` subprocess in [`_ensure_docker_artifact_registry_auth`](../../skaal/cli/deploy_cmd.py#L298-L335) breaks on machines without the gcloud CLI even when ADC is wired up.

### Problem 3 — Connection-access knowledge is triplicated

The same `(backend, kind) → env-var-key-set` mapping is repeated in three places, each in a different shape:

1. **Synth-side** — `SynthResult.env_vars` inside each synth module. Example: [`DynamoDBSynth.synthesize`](../../skaal/deploy/aws/dynamodb.py#L58) builds `env_key = f"{cfg.env_var_prefix}{ctx.slug_key}"` from `AwsConfig.dynamodb.env_var_prefix = "SKAAL_TABLE_"`.
2. **Manifest-side** — [`skaal/runtime/models.py::_connection_for_aws_resource`](../../skaal/runtime/models.py#L167-L242) and `_connection_for_gcp_resource`. Same template, re-derived.
3. **Runtime-side** — `skaal/runtime/aws/backends.py` factory functions that read those env vars.

A change to one silently breaks the others. Postgres is the worst case: AWS produces `_HOST` + `_SECRET_ARN`, GCP produces `_CONN` + `_SECRET`, and the runtime factory has to switch on `binding.connection.backend_name` to pick the right decoder.

### Problem 4 — AWS and GCP have different scoping shapes

- **GCP** requires `[env.<name>.backends.gcp].project`. Resources are named within a project; the project id flows into ARN-like resource paths.
- **AWS** uses region only. Resource names land in the calling account's flat namespace — two Skaal apps in the same account fight over the same `aws.dynamodb.Table(ctx.pulumi_name, ...)` names unless the user hand-prefixes `App.name`.
- The asymmetry leaks into every type: `BackendConfig.project` is optional and only meaningful on GCP; `BackendConfig.region` is meaningful on both but lives in two different code paths (`env.region` vs `env.backends["gcp"].region`).
- TOML overlay paths are deep and inconsistent: `[env.prod.backends.aws.options.lambda_defaults]` for AWS Lambda sizing vs `[env.prod.backends.gcp.options.cloud_run_defaults]` for the equivalent GCP slot. The "project" concept never appears.

### Problem 5 — Non-regression deploys are slow

Empirically (commit `c5db06e` non-regression run, kitchen-sink example on AWS):

- Container image build + push: ~80 s per artefact × 4–6 artefacts = 320–480 s.
- RDS `db.t3.micro` Postgres create: ~360 s.
- Pulumi resource graph apply: ~60 s overhead.
- Destroy step: 200–400 s.
- Per test budget today: 600–900 s deploy + ~300 s teardown.

Specific causes:

- **No shared base image.** Every per-resource Dockerfile re-runs `uv pip install -r pyproject.toml` against the same `skaal[runtime,aws]` extras.
- **The artefact hash invalidates on every Skaal source edit** in dev mode — [`_copy_skaal_source`](../../skaal/deploy/build.py#L263-L279) mirrors the entire `skaal/` package into every artefact dir.
- **RDS is on the critical path** — 6–10 min cold start.
- **Storage → compute is a hard serial barrier** in [`synthesize_stack`](../../skaal/deploy/program.py#L102-L107).
- **The non-regression conftest creates a fresh Pulumi stack per test** — no reuse.

### Problem 6 — Type duplication

Shadow types across deploy + binding + runtime:

| Concept | AWS type | GCP type | Notes |
|---|---|---|---|
| Compute scaffold | `LambdaScaffold` | `CloudRunScaffold` | Same shape: image + repo + role/SA + function/service |
| Pre-scaffold | `PreScaffold` (aws) | `PreScaffold` (gcp) | Identical dataclass, two copies |
| Shared artefact | `SharedLambdaArtifact` | `SharedCloudRunArtifact` | Identical |
| IAM config | `IamConfig` (aws) | `IamConfig` (gcp) | Same name, different shape |
| Storage kinds set | `_STORAGE_KINDS` × 3 | — | `aws/_lambda.py`, `gcp/_cloud_run.py`, `deploy/program.py` |
| Connection ref | 5 `*ConnectionRef` subclasses discriminated by `kind` | (shared) | No behaviour, just discriminator |
| Per-resource config lookup | `_aws_config_for_env` | `_gcp_config_for_env` | Duplicates `BaseDeployTarget.config_for(env)` |

`Overrides` carries thirteen optional fields, three concerns mixed:

- Routing: `backend`, `region`, `external`, `external_name`
- Sizing: `memory_mb`, `timeout_s`, `min_concurrency`, `max_concurrency`
- Runtime: `resilience`, `trigger`, `schedule_timezone`, `channel_buffer`
- Catch-all: `options`

`BackendConfig` mixes bootstrap connection info (`project`, `dataset`, `emulator`) with arbitrary synth-config overrides (`options`).

---

## Decision

This is an alpha-grade redesign with **no released `0.4.x` users**. We break what needs breaking, hard, and ship the new shape in one branch sweep. Six guiding decisions:

### Decision 1 — Permissions are inferred automatically from function source

The user does not write `permissions=(Permission(verb=READ, target="Sessions"), ...)`. The user writes:

```python
@app.function
async def login(email: str) -> str:
    user = await Sessions.get(email)              # → READ on Sessions (inferred)
    await Outbox.publish(LoginEvent(email))       # → WRITE on Outbox (inferred)
    return user.token
```

The inference layer walks the AST of each `@app.function` body, finds attribute accesses against known resource classes (subclasses of `Store` / `Relational` / `BlobStore` / `Channel`), maps the method name to a `PermissionVerb` via a typed per-primitive method table, and emits the `PermissionSet` automatically. The decorator surface stays empty in normal code. Explicit declaration is an escape hatch, not the default — see §2.4.

### Decision 2 — Every `Environment` requires a `project`

AWS and GCP both require a `project` string at the top level of the env config. The project becomes:

- A required resource-name prefix on every emitted Pulumi resource (`aws.dynamodb.Table("acme-prod-sessions", ...)`).
- A required tag/label on every emitted resource (`skaal:project = "acme"`).
- The GCP project id when the target is `gcp`.
- The IAM role/service-account naming key when the target is AWS/GCP.

Two Skaal apps in the same AWS account no longer collide. The shape symmetrises across targets, and the `BackendConfig.project` field stops being target-conditional.

### Decision 3 — Environments are plain Python; `skaal.toml` is deleted

The user instantiates `Environment` next to the `App`, in the same module (or a sibling one). Every typed sub-config (`LambdaConfig`, `PostgresConfig`, `CloudRunConfig`, …) is a pydantic model the IDE sees: autocomplete on field names, type-check on values, hover documentation, jump-to-definition, refactor-safe field renames.

```python
# app/main.py
from skaal import App, Environment
from skaal.deploy.aws import AwsEnvConfig, LambdaConfig, PostgresConfig

app = App("acme")

# ... resources, @app.function declarations ...

app.env("prod",
    target="aws",
    project="acme",
    region="us-east-1",
    aws=AwsEnvConfig(
        lambda_=LambdaConfig(memory_mb=1024, timeout_s=60),
        postgres=PostgresConfig(instance_class="db.t3.medium"),
    ),
)

app.env("dev",
    target="aws",
    project="acme-dev",
    region="us-east-1",
)

app.env("local", target="local")
```

`skaal deploy --env prod` loads the `App`, reads `app.envs["prod"]`, deploys. No TOML, no fallback.

For values that genuinely belong outside the code (account-specific secret refs, CI-injected project ids), the developer uses `os.environ[...]` at instantiation time or a deferred `secret(...)` helper that resolves at deploy time. Both are normal Python; both are visible to the IDE.

`skaal.toml` is **deleted**. The `BackendConfig` model, the nested `backends.<target>.options.<section>` overlay structure, and the TOML loaders all go away. The CLI's `--env` flag picks one of the keys in `app.envs`; that is the only configuration surface.

### Decision 4 — Unified resource-graph types under `skaal.resources`

A new package `skaal.resources` owns the cross-target data shape: `Resource`, `BoundResource`, `Blueprint`, `BoundPlan`, `ResourceKind`, `Edge`, `EdgeKind`, `SourceLocation`, `SchemaRef`, `ConnectionDescriptor`, `BackendWiring`, `IamAction`, `GcpRoleSpec`, `EnvVarKey`, `ApiRequirement`, `ApiRequirementSet`, `SecretRef`, `SecretProvider`, `Artefact`, `ArtefactPlan`, plus the type-aliases in §3.1.1 and the normalisers in `_identifiers.py`.

Adjacent packages own the *behavioural* surface that reads this data:

- `skaal.permissions` — `Permission`, `PermissionSet`, `PermissionVerb`, the AST walker (§2).
- `skaal.iam` — `RuntimeIdentity`, `IdentityOverride`, the per-target role planners (§5).
- `skaal.preflight` — API and IAM preflight checks (§6).

`skaal.inference.model` and `skaal.binding.model` are **deleted outright** — every import is updated in the same PR. No re-export shims, no compatibility properties. Alpha posture.

### Decision 5 — Backends own their wiring + IAM + API requirements

Each `BackendSpec` declares its `wiring: BackendWiring`. The wiring is the single declaration of:

- Env-var key template (`SKAAL_TABLE_{slug}` for DynamoDB).
- Per-verb AWS IAM actions (`READ` → `dynamodb:GetItem`, `dynamodb:Query`, …).
- Per-verb GCP roles (`READ` → `roles/datastore.user`).
- API requirements (`firestore.googleapis.com` for Firestore).

The synth, the runtime factory, the IAM planner, and the API preflight all consume this one declaration.

### Decision 6 — Pre-baked base images + parallel synth dispatch

The build layer renders one base image per `(target, python_version, extras)` triple, with `skaal[...]` pre-installed. Per-resource artefacts are thin layers (just `COPY user_pkg/` + the rendered `handler.py`). Deploy speed-up is multiplicative when N artefacts share extras.

The synth driver walks a dependency graph derived from inferred permissions (every compute resource depends on resources it has a `Permission` against). Pulumi parallelises within levels; the synth pass no longer serialises storage-before-compute.

---

## §1 — User-facing surface after these decisions

The shortest "deploy your app" recipe is one Python file:

```python
# app/main.py
from skaal import App, Store, Channel
from sqlmodel import SQLModel

app = App("acme")

class SessionRecord(SQLModel): ...
class LoginEvent(SQLModel): ...

class Sessions(Store[SessionRecord]): ...
class Outbox(Channel[LoginEvent]): ...

@app.function
async def login(email: str) -> str:
    user = await Sessions.get(email)
    await Outbox.publish(LoginEvent(email=email))
    return user.token

app.env("prod", target="aws", project="acme", region="us-east-1")
app.env("local", target="local")
```

```bash
$ skaal deploy --env prod
```

That is the entire interface for the common case — no permissions decoration, no IAM config, no separate config file. The framework infers permissions from the function body, derives required APIs from the bound backends, generates a per-function IAM role with exactly the actions the function calls, builds a thin Docker layer on top of the pre-baked Skaal runtime image, and provisions through Pulumi.

For richer per-env config, the IDE-typed sub-models compose inline:

```python
from skaal.deploy.aws import AwsEnvConfig, LambdaConfig, PostgresConfig
from skaal.iam import IdentityOverride
import os

app.env("prod",
    target="aws",
    project=os.environ.get("ACME_PROJECT", "acme"),
    region="us-east-1",
    aws=AwsEnvConfig(
        lambda_=LambdaConfig(memory_mb=1024, timeout_s=60, log_retention_days=30),
        postgres=PostgresConfig(instance_class="db.t3.medium", flavor="aurora_serverless_v2"),
    ),
    identities={
        "user_api": IdentityOverride(existing_arn=os.environ["CORP_API_ROLE_ARN"]),
    },
    overrides={
        Sessions: {"backend": "redis"},      # Class-keyed; resolved to resource id
    },
)
```

Every `=` lands on a pydantic field. Autocomplete shows `memory_mb`, `timeout_s`, `instance_class`; hover shows the docstring; type-check rejects `memory_mb="big"`; rename-refactor moves every call site at once.

The full set of decorator kwargs on `@app.function` shrinks to:

```python
# Decorator signature (not an invocation form).
@app.function(
    # Sizing — optional, falls back to AwsEnvConfig.lambda_ / GcpEnvConfig.cloud_run.
    memory_mb: int | None = None,
    timeout_s: float | None = None,
    # Resilience — optional, default is no retry / breaker / limit.
    retry: RetryPolicy | None = None,
    circuit_breaker: CircuitBreakerPolicy | None = None,
    rate_limit: RateLimitPolicy | None = None,
    bulkhead: BulkheadPolicy | None = None,
    # Permission overrides — escape hatches only (§2.5).
    # `StorageResource`, `ComputeRef` are TypeAliases declared in §3.1.1.
    reads: tuple[StorageResource, ...] = (),
    writes: tuple[StorageResource, ...] = (),
    invokes: tuple[ComputeRef, ...] = (),
    admins: tuple[StorageResource, ...] = (),
    # Identity sharing — see §2.6. A sibling FunctionRef shares that
    # function's identity; a string names a fresh shared identity.
    identity: ComputeRef | str | None = None,
)
```

Routing fields (`backend`, `region`, `external`) move off the decorator entirely — they are type-level (`Store[T, Redis]` for pin) or env-level (`Environment.overrides`). The decorator stops being a config bag.

---

## §2 — Permission inference (`skaal.permissions`)

### §2.1 Module layout

```
skaal/permissions/
├── __init__.py
├── verbs.py             # `PermissionVerb`, `Permission`, `PermissionSet`
├── method_table.py      # Primitive-method → verb mapping (closed table)
├── infer.py             # `infer_permissions(fn) -> PermissionSet`
└── _ast_walker.py       # The AST visitor doing the inference
```

`RuntimeIdentity` and the `plan_identities(bound)` planner live in `skaal.iam` (§5) alongside the per-target role builders — keeping the planner and its inputs in one module lets the IAM tests run without importing the AST walker.

### §2.2 `Permission` and `PermissionVerb`

```python
class PermissionVerb(StrEnum):
    READ = "read"          # GET, query, scan, exists, list
    WRITE = "write"        # PUT, DELETE, INSERT, UPDATE, upsert, publish
    SUBSCRIBE = "subscribe"  # Channel.consume side
    INVOKE = "invoke"      # Cross-function call
    ADMIN = "admin"        # Schema changes, ACL changes — never inferred, always explicit


class Permission(BaseModel):
    """One typed permission edge: actor needs `verb` against `target`.

    The constructor accepts a resource class, a `@app.function` callable,
    or the canonical `<module>:<qualname>` id string — a `BeforeValidator`
    normalises all three to the id string. The stored `target` field is
    always the canonical id so JSON round-trips and lock-file entries
    stay stable.

    Construction styles all yield the same model:

        Permission(verb=READ, target=Sessions)           # class — preferred
        Permission(verb=INVOKE, target=other_function)   # callable — preferred
        Permission(verb=READ, target="app.main:Sessions") # id string — fallback
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    target: Annotated[str, BeforeValidator(_normalize_target_to_id)]
    # Source provenance — `inferred` (default) means the AST walker
    # produced this; `explicit` means the user passed `reads=` / `writes=`.
    source: Literal["inferred", "explicit"] = "inferred"


def _normalize_target_to_id(value: ResourceIdentifier) -> str:
    """Resolve a class / callable / id string to the canonical resource id.

    Used as a `BeforeValidator` on every field that names a resource. Lives
    in `skaal.resources._identifiers` so every model can import it without
    a cycle.

    `pydantic` passes the raw input to validators, so the runtime type is
    effectively `object`; the `ResourceIdentifier` annotation documents
    the accepted contract and lets static type-checkers reject obviously
    wrong constructions at the call site.
    """
    from skaal.resources import Resource
    if isinstance(value, str):
        return value
    if isinstance(value, type) or callable(value):
        return Resource.id_for(value)
    raise TypeError(
        f"Expected a resource class, @app.function callable, or id string; got {value!r}."
    )


class PermissionSet(BaseModel):
    """An immutable set of Permissions for one compute resource.

    Stored as a sorted tuple (not `frozenset`) because pydantic's frozenset
    serialisation order is implementation-defined, which would perturb the
    bound-plan fingerprint across runs. A `model_validator` dedupes and
    sorts on construction.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    permissions: tuple[Permission, ...] = ()

    @model_validator(mode="after")
    def _dedup_and_sort(self) -> PermissionSet:
        unique = sorted(set(self.permissions), key=lambda p: (p.target, p.verb.value))
        return self.model_copy(update={"permissions": tuple(unique)})

    def with_inferred(self, *new: Permission) -> PermissionSet:
        """Union, marking `source = 'inferred'` on new entries."""
        ...

    def by_target(self) -> Mapping[str, frozenset[PermissionVerb]]:
        """Group by target id; consumed by the IAM planner."""
        ...
```

### §2.3 The method table

Closed, typed, lives in `skaal/permissions/method_table.py`:

```python
# Each primitive has a frozen mapping of method name → verb.
# The AST walker uses these tables to resolve `<ResourceClass>.<method>(...)`.
STORE_METHODS: Mapping[str, PermissionVerb] = MappingProxyType({
    "get": PermissionVerb.READ,
    "query": PermissionVerb.READ,
    "scan": PermissionVerb.READ,
    "exists": PermissionVerb.READ,
    "list": PermissionVerb.READ,
    "put": PermissionVerb.WRITE,
    "delete": PermissionVerb.WRITE,
    "update": PermissionVerb.WRITE,
    "upsert": PermissionVerb.WRITE,
})

RELATIONAL_METHODS: Mapping[str, PermissionVerb] = MappingProxyType({
    "select": PermissionVerb.READ,
    "get": PermissionVerb.READ,
    "find": PermissionVerb.READ,
    "query": PermissionVerb.READ,
    "exec": PermissionVerb.READ,        # Default; INSERT/UPDATE/DELETE
                                        # statements upgrade to WRITE at the
                                        # AST level if we can parse them.
    "insert": PermissionVerb.WRITE,
    "update": PermissionVerb.WRITE,
    "delete": PermissionVerb.WRITE,
    "upsert": PermissionVerb.WRITE,
    "save": PermissionVerb.WRITE,
})

BLOB_METHODS: Mapping[str, PermissionVerb] = MappingProxyType({
    "get": PermissionVerb.READ,
    "read": PermissionVerb.READ,
    "exists": PermissionVerb.READ,
    "list": PermissionVerb.READ,
    "stream": PermissionVerb.READ,
    "put": PermissionVerb.WRITE,
    "write": PermissionVerb.WRITE,
    "delete": PermissionVerb.WRITE,
    "upload": PermissionVerb.WRITE,
})

CHANNEL_METHODS: Mapping[str, PermissionVerb] = MappingProxyType({
    "publish": PermissionVerb.WRITE,
    "send": PermissionVerb.WRITE,
    "subscribe": PermissionVerb.SUBSCRIBE,
    "consume": PermissionVerb.SUBSCRIBE,
    "peek": PermissionVerb.READ,
})

SECRET_METHODS: Mapping[str, PermissionVerb] = MappingProxyType({
    "resolve": PermissionVerb.READ,
    "get": PermissionVerb.READ,
})


# The catch-all fallback when a method is not in any table — the analyzer
# emits a build-time warning and conservatively adds both READ and WRITE.
UNKNOWN_METHOD_FALLBACK: frozenset[PermissionVerb] = frozenset({
    PermissionVerb.READ, PermissionVerb.WRITE,
})
```

The tables are closed because the primitives are closed. Adding a method to `Store` requires updating `STORE_METHODS` in the same commit — caught by `tests/permissions/test_method_table_completeness.py` which uses `inspect` to verify every public method on every primitive is in its table.

### §2.4 The AST walker

```python
def infer_permissions(fn: Callable[..., Any], *, app: App) -> PermissionSet:
    """Walk `fn`'s source and infer the permissions it needs.

    Algorithm:
      1. `source = inspect.getsource(fn)` → `tree = ast.parse(source)`.
      2. Walk `tree` collecting:
         a. Every `Attribute` access whose root is a `Name` in `app`'s
            resource registry: `Sessions.get` → (Sessions, "get").
         b. Every `Call` whose `func` is a known resource method.
         c. Every `app.invoke(...)` / `app.invoke_stream(...)` whose
            first arg is a string literal pointing at another @app.function.
         d. Every `.native()` call: emit a build-time warning + fall back
            to UNKNOWN_METHOD_FALLBACK on the resource (the user is using
            the raw SDK and we can't see what they're calling).
      3. For each (resource_class, method_name) pair, look up the verb in
         the primitive's method table. Emit `Permission(verb, target_id)`.
      4. For helper calls *defined in the same module*, recurse with a
         depth limit of 2. Beyond depth 2, emit a build-time warning and
         require explicit declaration.
      5. Return the resulting `PermissionSet` with every entry marked
         `source = "inferred"`.

    The walker is purely lexical — no exec, no import. It runs at
    `@app.function` decoration time so build-time errors land at module
    import, not at deploy.
    """
```

Known limitations the walker reports honestly:

- **`.native()` SDK calls**: the user is bypassing the primitive surface. The walker emits a `WARNING: cannot infer permissions for native client calls on Sessions; add reads=/writes= or use the Store API` message at decoration time and falls back to coarse permissions on that resource only.
- **Dynamic dispatch**: `getattr(Sessions, method_name)(...)` is opaque; same warning.
- **Captured-variable indirection**: `s = Sessions; await s.get(...)` is detected via single-assignment tracking; deeper aliasing falls back to a warning.
- **Cross-module helpers** beyond depth 2: warning + require explicit.

The warnings are surfaced in `skaal plan` output (a new `permissions` section) and in `skaal where` so the user always knows when inference fell back.

### §2.5 Explicit escape hatches

When inference can't see through:

```python
from skaal import permissions

@app.function(reads=(Sessions, Tokens), writes=(Outbox,), invokes=(login,))
async def admin_action(email: str) -> None:
    # Heavy use of .native() the AST walker can't introspect
    ddb = await Sessions.native()
    ddb.batch_writer().put_item(...)
```

`reads=` / `writes=` / `invokes=` / `admins=` accept tuples of typed references (see the §3.1.1 aliases). Merge semantics:

- **Per-resource, additive.** `reads=(Sessions,)` adds `Permission(verb=READ, target=Sessions, source="explicit")` to whatever inference produced for that resource — it does **not** replace it. If inference also detected `WRITE` on `Sessions` via a `Sessions.put(...)` call, both verbs are kept.
- **Suppression** is a separate escape hatch: `@app.function(suppress=(Sessions,))` removes every inferred permission against that resource, letting the user opt out of permissions inference for one target without disabling it everywhere. Rare; typically only used when `.native()` is the entire body.
- **`ADMIN` is never inferred.** It is only ever set via `admins=(MyTable,)` because schema migrations and ACL changes need deliberate opt-in.

`identity=` is the other escape hatch (see §2.6).

### §2.6 `RuntimeIdentity` and the planner

`RuntimeIdentity` lives in `skaal.iam.identity` (not `skaal.permissions`) — colocated with the per-target role builders in §5.1. Restated here for cross-reference:

```python
# In skaal/iam/identity.py
NormalizedResourceId: TypeAlias = Annotated[str, BeforeValidator(_normalize_target_to_id)]


class RuntimeIdentity(BaseModel):
    """Target-agnostic identity backing one or more compute resources."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str                                # Stable id (slug) — IAM resource name
    permissions: PermissionSet
    bound_to: tuple[NormalizedResourceId, ...] = ()
    existing_principal: str | None = None  # ARN (AWS) / SA email (GCP) — see §2.7


def plan_identities(bound: BoundPlan) -> tuple[RuntimeIdentity, ...]:
    """Build one identity per compute resource (default: one per resource).

    Multiple compute resources can share an identity by naming a sibling
    function or a string identity name on the decorator:

        @app.function
        async def login(email: str) -> str: ...

        @app.function(identity=login)            # callable — share login's identity
        async def logout(token: str) -> None: ...

        @app.function(identity="user_api")       # string — name a new shared identity
        async def refresh(token: str) -> str: ...

    Whether `identity=` is a callable or a string, both functions then
    share one IAM role / service account; permissions are the union of
    both function bodies' inferred permissions.

    Default (no `identity=`): one identity per @app.function, named after
    the resource id slug.
    """
```

### §2.7 Pre-existing principals

For corporate environments where Skaal doesn't have `iam.CreateRole`, the identity-id key on the env's `identities` map points at an existing role / SA:

```python
from skaal.iam import IdentityOverride
import os

app.env("prod",
    target="aws", project="acme", region="us-east-1",
    identities={
        # Identity id matches `@app.function(identity="user_api")`
        # or the slug of an un-shared @app.function name.
        "user_api": IdentityOverride(existing_arn=os.environ["CORP_API_ROLE_ARN"]),
        login:      IdentityOverride(existing_arn=os.environ["CORP_LOGIN_ROLE_ARN"]),
    },
)
```

The planner attaches an inline `aws.iam.RolePolicy` (or `gcp.projects.IAMMember`) to the existing role instead of creating a new one. `skaal preflight` checks that the role exists and that the deploy identity has `iam:PutRolePolicy` against it; the deploy fails fast otherwise.

---

## §3 — Resource graph (`skaal.resources`)

### §3.1 Layout

```
skaal/resources/
├── __init__.py
├── _types.py            # TypeAliases used across the package — see §3.1.1
├── _identifiers.py      # _normalize_target_to_id, _normalize_backend_to_name
├── kinds.py             # ResourceKind + STORAGE_KINDS/COMPUTE_KINDS sets
├── source.py            # SourceLocation, SchemaRef
├── overrides.py         # Routing, Sizing, RuntimeMetadata, Overrides
├── edge.py              # Edge, EdgeKind
├── secret.py            # SecretRef, SecretProvider, secret(...) helper
├── connection.py        # EnvVarKey, ConnectionDescriptor, BackendWiring,
│                        # IamAction, GcpRoleSpec, RuntimeOptionValue
├── apis.py              # ApiRequirement, ApiRequirementSet
├── resource.py          # Resource, BoundResource
├── plan.py              # Blueprint, BoundPlan
└── artefact.py          # Artefact, ArtefactPlan
```

`skaal.inference.model` and `skaal.binding.model` are **deleted**. Every internal import is rewritten to `from skaal.resources import ...` in the same PR.

`Permission`, `PermissionSet`, and `PermissionVerb` live in `skaal.permissions` (data + AST walker — see §2). `RuntimeIdentity` and `IdentityOverride` live in `skaal.iam` next to the per-target role planners (see §5). Decision 4's type list above is the public surface of `skaal.resources` only; the cross-package public re-exports are listed in §3.5.

### §3.1.1 Type aliases

A small set of `TypeAlias` declarations carry the typed-id convention through every signature without polluting individual fields with the same long union:

```python
from typing import Any, TypeAlias
from skaal.backends._base import Backend
from skaal.decorators import FunctionRef
from skaal.storage import Store, Relational, BlobStore, Channel

# Any of the four storage primitives — what `reads=`, `writes=`, `admins=`,
# and `overrides` keys accept at the API boundary.
StorageResource: TypeAlias = (
    type[Store[Any]] | type[Relational[Any]] | type[BlobStore[Any]] | type[Channel[Any]]
)

# Any compute reference — what `invokes=` and `identity=` accept.
ComputeRef: TypeAlias = FunctionRef[..., Any]

# Any resource the user can name in Python. The id-string form is the
# fallback for cases where the class isn't importable in scope.
ResourceIdentifier: TypeAlias = StorageResource | ComputeRef | str

# Any backend reference. Token classes live in `skaal.backends.tokens`;
# the string form is the canonical registered name.
BackendIdentifier: TypeAlias = type[Backend[Any]] | str

# JSON-serialisable scalar values flowing through ConnectionDescriptor.options.
RuntimeOptionValue: TypeAlias = str | int | float | bool
```

These aliases appear in every signature below. The normalisers in `_identifiers.py` accept the corresponding union and return a `str` — pydantic models still store the canonical id, the API surface accepts the rich form.

### §3.2 `Overrides` split

Three sub-models, one composite — the flat 13-field bag goes away:

```python
class Sizing(BaseModel):
    """Deploy-time provisioning knobs for compute resources."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    memory_mb: int | None = None
    timeout_s: float | None = None
    min_concurrency: int | None = None
    max_concurrency: int | None = None


class RuntimeMetadata(BaseModel):
    """Runtime-only knobs that don't influence infrastructure shape."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    resilience: ResiliencePolicies | None = None
    trigger: Schedule | None = None
    schedule_timezone: str | None = None
    channel_buffer: int | None = None


class Routing(BaseModel):
    """How this resource is bound (type-pin only — env-level routing
    lives on `Environment.overrides`, not on the resource)."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Canonical backend name (from the `Store[T, B]` generic). Accepts a
    # `Backend` token class at construction; stored as the registered name.
    backend: Annotated[str | None, BeforeValidator(_normalize_backend_to_name)] = None
    external: bool = False
    # When `external=True`, the key under `Environment.externals` to read
    # the user-supplied connection from. `None` falls back to the backend
    # name (so `Store[T, Postgres]` + `external=True` reads `externals["postgres"]`).
    external_name: str | None = None


class Overrides(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    routing: Routing = Routing()
    sizing: Sizing = Sizing()
    runtime: RuntimeMetadata = RuntimeMetadata()
    permissions: PermissionSet = PermissionSet()
    identity: str | None = None        # See §2.6
    options: dict[str, str] = {}       # `App.mount` path, etc.
```

No proxy properties. Every call site reads `overrides.routing.backend`, `overrides.sizing.memory_mb`, etc. directly. The `@app.function` decorator builds the nested model from its kwargs.

### §3.3 `ConnectionDescriptor` and `BackendWiring`

This is the canonical fix for **Problem 3**:

```python
class EnvVarKey(BaseModel):
    """One env-var name templated against a resource slug."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    role: Literal["primary", "secondary", "tertiary"] = "primary"


class ConnectionDescriptor(BaseModel):
    """Cold-start contract for one bound resource — synth and runtime
    both consume this. Replaces the five `*ConnectionRef` subclasses."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ResourceKind
    backend_name: str
    env_var_keys: tuple[EnvVarKey, ...]
    options: dict[str, RuntimeOptionValue] = Field(default_factory=dict)


class IamAction(BaseModel):
    """One verb → AWS IAM action mapping for a backend."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    actions: tuple[str, ...]              # ("dynamodb:GetItem", "dynamodb:Query", ...)
    resource_arn_template: str | None = None  # For scoping; falls back to "*"


class GcpRoleSpec(BaseModel):
    """One verb → GCP role mapping for a backend."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    role: str                             # "roles/datastore.user"
    scope: Literal["project", "resource"] = "resource"


class BackendWiring(BaseModel):
    """One declarative spec per backend.

    Lives next to the `Backend` token in `skaal/backends/wiring/<name>.py`.
    The synth, runtime factory, IAM planner, and API preflight all read
    from this same object.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    backend_name: str
    kind: ResourceKind
    env_var_template: tuple[str, ...]        # ("SKAAL_TABLE_{slug}",)
    iam_actions: tuple[IamAction, ...] = ()
    gcp_roles: tuple[GcpRoleSpec, ...] = ()
    api_requirements: tuple[ApiRequirement, ...] = ()
```

### §3.4 `Edge`, `Resource`, `BoundResource`, `Blueprint`, `BoundPlan`

```python
class EdgeKind(StrEnum):
    READS = "reads"
    WRITES = "writes"
    PUBLISHES = "publishes"
    SUBSCRIBES = "subscribes"
    INVOKES = "invokes"


class Edge(BaseModel):
    """A directed edge in the resource graph (compute → storage,
    compute → compute, …). The binder derives edges from each compute
    resource's `Permission` set; consumers (the deploy DAG walker, the
    `skaal map` viewer) read them without re-deriving."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: Annotated[str, BeforeValidator(_normalize_target_to_id)]
    target: Annotated[str, BeforeValidator(_normalize_target_to_id)]
    kind: EdgeKind


class Resource(BaseModel):
    """An un-bound resource (was `BlueprintResource`).

    `overrides.permissions` is populated by `infer_permissions(fn)` for
    FUNCTION / ASGI_SERVICE / SCHEDULE / JOB kinds at decoration time;
    empty for storage kinds.
    """
    model_config = ConfigDict(frozen=True, extra="forbid",
                              arbitrary_types_allowed=True)

    id: str                                   # `<module>:<qualname>`
    kind: ResourceKind
    source: SourceLocation
    schema_: SchemaRef | None = Field(default=None, alias="schema")
    indexes: tuple[SecondaryIndex, ...] = ()
    overrides: Overrides = Field(default_factory=Overrides)


class BoundResource(BaseModel):
    """A `Resource` bound to one concrete backend.

    `connection` is populated by the binder; `identity_id` references the
    `RuntimeIdentity` this resource runs as (compute kinds only).
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    resource: Resource
    backend: str                              # Canonical name from registry
    region: str | None = None
    options: dict[str, RuntimeOptionValue] = Field(default_factory=dict)
    pinned: bool
    connection: ConnectionDescriptor
    identity_id: str | None = None


class Blueprint(BaseModel):
    """Un-bound resource graph — was `InferredPlan`."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    app: str
    project: str                              # Required (see Decision 2)
    resources: tuple[Resource, ...] = ()
    edges: tuple[Edge, ...] = ()
    fingerprint: str = ""


class BoundPlan(BaseModel):
    """Bound resource graph — was `Plan`."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    app: str
    project: str                              # Required, mirrors Blueprint.project
    environment: str
    resources: tuple[BoundResource, ...] = ()
    edges: tuple[Edge, ...] = ()
    # `RuntimeIdentity` is imported from `skaal.iam` via a TYPE_CHECKING
    # block + `from __future__ import annotations` so `skaal.resources.plan`
    # can name the type without importing `skaal.iam` eagerly (avoids the
    # cycle: iam → resources for `PermissionSet`, resources → iam for the
    # identity tuple).
    identities: tuple[RuntimeIdentity, ...] = ()
    api_requirements: ApiRequirementSet
    app_fingerprint: str = ""
    bound_fingerprint: str = ""

    # Lookup helpers — accept the typed-id convention (§3.6).
    def resources_by_kind(self, *kinds: ResourceKind) -> tuple[BoundResource, ...]: ...
    def resource_for(self, target: ResourceIdentifier) -> BoundResource | None: ...
    def identity_for(self, target: ResourceIdentifier) -> RuntimeIdentity | None: ...
```

### §3.5 `ApiRequirement`, `SecretRef`, and other shared models

The deploy and runtime layers consume a handful of small typed models declared here so neither side has to redefine them:

```python
class ApiRequirement(BaseModel):
    """One cloud API a backend declares it needs enabled before deploy.

    `service` is target-specific:
      - GCP: a `serviceusage.googleapis.com`-format service name.
      - AWS: a sentinel like `"aws:rds"` that the preflight uses to check
        the caller's IAM grant for `rds:Create*` etc.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    target: Target
    service: str
    reason: str = ""                          # Human-readable trace


class ApiRequirementSet(BaseModel):
    """An immutable, deterministically-ordered set of `ApiRequirement`s."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    requirements: tuple[ApiRequirement, ...] = ()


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
    if isinstance(provider, str):
        provider = SecretProvider(provider)
    return SecretRef(provider=provider, key=key)
```

`SecretRef` is the single deferred-value type that flows through `EnvOverride.options` and `ExternalConfig.dsn` / `arn` — see §4.4 for the field-level typing.

### §3.6 Class-as-identifier convention

Every field that names a resource or backend accepts the typed Python object (class or callable) at construction; the field stores the canonical id string for storage, serialisation, and fingerprinting. The conversion runs once at pydantic validation time via two normalisers in `skaal.resources._identifiers`:

- `_normalize_target_to_id(value: ResourceIdentifier) -> str` — resource id form `<module>:<qualname>`.
- `_normalize_backend_to_name(value: BackendIdentifier) -> str` — registered backend name.

Both aliases are declared in §3.1.1.

The convention applies to:

| Surface | Field / kwarg | Accepts | Stores |
|---|---|---|---|
| `Permission` | `target` | resource class, `@app.function` callable, id string | id string |
| `RuntimeIdentity` | `bound_to` | tuple of callables / id strings | tuple of id strings |
| `@app.function` | `identity` | sibling callable, name string, `None` | name string or `None` |
| `@app.function` | `reads` / `writes` / `admins` | tuple of resource classes | normalised internally to `Permission` set |
| `@app.function` | `invokes` | tuple of callables | normalised internally to `Permission(verb=INVOKE)` set |
| `Environment` | `overrides` keys | class or id string | id string |
| `Environment` | `identities` keys | callable or name string | name string |
| `EnvOverride` | `backend` | `Backend` token class or name string | name string |
| `ExternalConfig` | `backend` | `Backend` token class or name string | name string |
| `@app.external` | `backend` | `Backend` token class or name string | name string |
| Lookup helpers (`bound.identity_for`, `bound.resource_for`) | argument | class / callable / id string | — |

What the convention does **not** touch:

- `Resource.id`, `BoundResource.connection.env_var_keys`, `LockEntry` keys, `Edge.source` / `Edge.target` (the *stored* string values; the *constructor* still accepts class/callable), the `Blueprint` / `BoundPlan` JSON dump, and every fingerprint input — these are the canonical string form on disk.
- CLI args (`skaal where <id>`, `skaal destroy <stack>`) — argv is string-typed by definition.
- Error messages — `"resource 'app.main:Sessions' has no synth registered"` reads better than the class repr.

The rule for contributors adding new fields: if a value names something the user has a Python reference to, accept the reference and normalise. If the value is a free-form string that has no Python type behind it (URL, ARN, region code), keep it `str`.

### §3.7 `Artefact` and `ArtefactPlan`

```python
class Artefact(BaseModel):
    """One buildable Docker image + its build context.

    Multiple `BoundResource`s share an `Artefact` when they ship the same
    handler+pyproject+source-tree shape.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    fingerprint: str
    base_image: str
    build_context: Path
    bound_resources: tuple[str, ...]


class ArtefactPlan(BaseModel):
    """The build layer's view of a `BoundPlan`."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    artefacts: tuple[Artefact, ...]
    bindings: Mapping[str, str]              # resource_id → artefact_id
```

---

## §4 — Environment (Python-only)

### §4.1 The model

`Environment` is a pydantic model the developer instantiates directly. Every typed sub-config is a normal pydantic field — the IDE sees the full tree.

```python
class Environment(BaseModel):
    """One deployment environment.

    Instantiated in Python next to the App via `app.env("name", **kwargs)`.
    Every typed sub-model (`AwsEnvConfig`, `GcpEnvConfig`, …) is reachable
    via attribute access; IDE autocomplete and type-checking work end to
    end.
    """
    model_config = ConfigDict(frozen=True, extra="forbid",
                              arbitrary_types_allowed=True)

    name: str                                   # Set by `app.env(name, ...)`
    target: Target
    project: str                                # Required (Decision 2)
    # Required for AWS / GCP; defaults to `"local"` only when target == LOCAL.
    # A `model_validator` rejects an empty/unset region for cloud targets.
    region: str = "local"
    account_id: str | None = None               # AWS: inferred via STS preflight (§6.3) if absent

    @model_validator(mode="after")
    def _require_region_for_cloud_targets(self) -> Environment:
        if self.target is not Target.LOCAL and self.region == "local":
            raise ValueError(
                f"Environment {self.name!r} targets {self.target.value!r} — "
                "a real `region` is required (e.g. 'us-east-1', 'us-central1')."
            )
        return self

    # Per-target typed sub-configs. Every env has every field so IDE
    # autocomplete is uniform; only the one matching `target` is consumed
    # at deploy time. The other two stay at their defaults and are ignored.
    aws: AwsEnvConfig = Field(default_factory=AwsEnvConfig)
    gcp: GcpEnvConfig = Field(default_factory=GcpEnvConfig)
    local: LocalEnvConfig = Field(default_factory=LocalEnvConfig)

    # Identity overrides keyed by identity id (matches `identity=` on
    # `@app.function`). Class references are auto-resolved to the
    # function's resource id at validation time.
    identities: dict[str, IdentityOverride] = Field(default_factory=dict)

    # Resource-level routing overrides keyed by resource id or class.
    # `Sessions` (a class) is resolved to `"app.main:Sessions"` at
    # validation time so the user never types the id string.
    overrides: dict[str, EnvOverride] = Field(default_factory=dict)

    # External backends keyed by external name.
    externals: dict[str, ExternalConfig] = Field(default_factory=dict)

    def with_(self, **changes: Any) -> Environment:
        """Return a copy with the supplied fields replaced.

        Lets a base env be reused across several declared envs:

            base = Environment(target="aws", region="us-east-1",
                               aws=AwsEnvConfig(lambda_=LambdaConfig(memory_mb=1024)))
            app.envs["prod"] = base.with_(name="prod", project="acme-prod")
            app.envs["dev"]  = base.with_(name="dev",  project="acme-dev")
        """
        return self.model_copy(update=changes)
```

`App.env(name, **kwargs)` is the conventional constructor — instantiates the model, sets `name`, stores in `app.envs`. `app.envs` is a regular `dict[str, Environment]`; users can also assign directly (`app.envs["prod"] = Environment(...)`) when they want to share envs via factory functions.

### §4.2 Per-target sub-configs

The `AwsEnvConfig` and `GcpEnvConfig` models are flat aggregations of the existing typed configs (renamed from `AwsConfig`/`GcpConfig` for clarity). Every field is one composed pydantic model:

```python
class AwsEnvConfig(BaseModel):
    """All AWS-specific knobs for one environment.

    Every field carries a sensible default; the user only overrides what
    they care about. IDE autocomplete on `AwsEnvConfig(` lists every
    sub-config. The sub-config types are AWS-specific — `AwsPostgresConfig`
    targets RDS / Aurora, distinct from `GcpPostgresConfig` (Cloud SQL).
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    lambda_: LambdaConfig = Field(default_factory=LambdaConfig)
    apigw: ApiGatewayConfig = Field(default_factory=ApiGatewayConfig)
    dynamodb: DynamoDBConfig = Field(default_factory=DynamoDBConfig)
    s3: S3Config = Field(default_factory=S3Config)
    postgres: AwsPostgresConfig = Field(default_factory=AwsPostgresConfig)
    redis: AwsRedisConfig = Field(default_factory=AwsRedisConfig)
    sqs: SqsConfig = Field(default_factory=SqsConfig)
    eventbridge: EventBridgeConfig = Field(default_factory=EventBridgeConfig)
    secrets: AwsSecretsConfig = Field(default_factory=AwsSecretsConfig)
    ecr: EcrConfig = Field(default_factory=EcrConfig)


class GcpEnvConfig(BaseModel):
    """All GCP-specific knobs for one environment."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    cloud_run: CloudRunConfig = Field(default_factory=CloudRunConfig)
    cloud_run_asgi: CloudRunAsgiConfig = Field(default_factory=CloudRunAsgiConfig)
    cloud_run_job: CloudRunJobConfig = Field(default_factory=CloudRunJobConfig)
    artifact_registry: ArtifactRegistryConfig = Field(default_factory=ArtifactRegistryConfig)
    firestore: FirestoreConfig = Field(default_factory=FirestoreConfig)
    gcs: GcsConfig = Field(default_factory=GcsConfig)
    pubsub: PubsubConfig = Field(default_factory=PubsubConfig)
    postgres: GcpPostgresConfig = Field(default_factory=GcpPostgresConfig)
    bigquery: BigQueryConfig = Field(default_factory=BigQueryConfig)
    cloud_scheduler: CloudSchedulerConfig = Field(default_factory=CloudSchedulerConfig)
    cloud_tasks: CloudTasksConfig = Field(default_factory=CloudTasksConfig)
    secrets: GcpSecretsConfig = Field(default_factory=GcpSecretsConfig)


class LocalEnvConfig(BaseModel):
    """Local-runtime knobs. Mostly empty — kept for shape symmetry."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8000


class IdentityOverride(BaseModel):
    """Override for one `RuntimeIdentity`."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    existing_arn: str | None = None             # AWS pre-existing role
    existing_sa: str | None = None              # GCP pre-existing SA email


class EnvOverride(BaseModel):
    """Per-resource env-level routing override.

    Constructor accepts a `Backend` token class or its name string; both
    normalise to the canonical backend name via the typed-id convention
    (see §3.6).

        EnvOverride(backend=Redis)               # token class — preferred
        EnvOverride(backend="redis")             # name string — fallback
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: Annotated[str, BeforeValidator(_normalize_backend_to_name)]
    region: str | None = None
    # `SecretRef` values are resolved against the env's secret backend at
    # bind time (env-shaped) or wired as a runtime-resolved value (storage
    # credentials). Plain `str` is used as-is.
    options: dict[str, str | SecretRef] = Field(default_factory=dict)


class ExternalConfig(BaseModel):
    """User-supplied connection for an `@app.external` resource."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: Annotated[str, BeforeValidator(_normalize_backend_to_name)]
    dsn: str | SecretRef | None = None          # SQL DSN, redis URL, …
    arn: str | SecretRef | None = None          # AWS resource ARN
    options: dict[str, str | SecretRef] = Field(default_factory=dict)


def _normalize_backend_to_name(value: Any) -> str:
    """Resolve a `Backend` token class or its name string to the canonical name.

    Lives in `skaal.resources._identifiers` next to `_normalize_target_to_id`.
    """
    from skaal.backends._base import Backend
    if isinstance(value, str):
        return value
    if isinstance(value, type) and issubclass(value, Backend):
        return value.name
    raise TypeError(
        f"Expected a `Backend` token class or backend-name string; got {value!r}."
    )
```

### §4.3 Class- and function-keyed shortcuts

`overrides` and `identities` accept class / callable references as dict keys; a pydantic `model_validator` resolves them to canonical resource ids at validation time:

```python
class Sessions(Store[SessionRecord]): ...

@app.function(identity="user_api")
async def login(email: str) -> str: ...

app.env("prod",
    target="aws", project="acme", region="us-east-1",
    overrides={
        Sessions: EnvOverride(backend="redis"),         # → "app.main:Sessions"
    },
    identities={
        "user_api": IdentityOverride(existing_arn=os.environ["CORP_API_ROLE_ARN"]),
    },
)
```

The user never types `"app.main:Sessions"` themselves — the class reference is enough, and `find usages` on `Sessions` still finds the override.

### §4.4 Deferred secrets via `secret(...)`

For values that must resolve at deploy time (cross-env-shared apps, CI secrets injection), the `secret(provider, key)` helper from §3.5 returns a `SecretRef`:

```python
from skaal import secret, SecretProvider

app.env("prod",
    target="aws", project="acme", region="us-east-1",
    externals={
        "legacy_db": ExternalConfig(
            backend=Postgres,
            dsn=secret(SecretProvider.AWS_SECRETS_MANAGER, "prod/db/dsn"),
        ),
    },
)
```

The binder resolves `SecretRef` instances against the env's secret backend at bind time (for env-shaped values like a DSN string) or wires them as runtime-resolved values (for storage credentials that should never appear in the bound plan). Every field that accepts a deferred value is typed `str | SecretRef` (or `str | SecretRef | None`) — see `EnvOverride.options`, `ExternalConfig.dsn`, `ExternalConfig.arn`, `ExternalConfig.options` above.

For trivial cases the user can also just `os.environ[...]` at module-load time — both forms are visible to the IDE.

### §4.5 Discovery

`skaal deploy --env prod` resolves the App via the existing `app_spec` mechanism (CLI arg → `[tool.skaal].app` in `pyproject.toml` → `SKAAL_APP` env var), then reads `app.envs["prod"]`. If the key is missing, the CLI prints the available keys and exits.

`pyproject.toml` retains its `[tool.skaal]` block for the `app` reference and CLI defaults — those are package metadata, not deploy config. Concretely the only TOML the user touches is:

```toml
[tool.skaal]
app = "app.main:app"
default_environment = "local"
```

That's two lines, unchanged from today. The `[env.*]` blocks of the old `skaal.toml` are deleted.

### §4.6 What the user does NOT write

After §4 lands, these no longer exist:

- `skaal.toml` (the file is deleted from `examples/`).
- `BackendConfig`, `[env.<name>.backends.<target>]`, `[env.<name>.backends.<target>.options.*]`.
- The `Environment.load(...)` / `load_environment(...)` / `load_environments(...)` TOML loaders in `skaal.binding.environment`.
- `pyproject.toml` `[tool.skaal.envs.*]` blocks (never existed but tempting; rejected).

---

## §5 — IAM planner (`skaal.iam`)

### §5.1 Module layout

```
skaal/iam/
├── __init__.py
├── identity.py            # RuntimeIdentity, IdentityOverride, plan_identities(bound)
├── aws.py                 # PlannedRole, iam_role_for(identity, wirings, ctx)
└── gcp.py                 # PlannedServiceAccount, service_account_for(identity, wirings, ctx)
```

### §5.2 `iam_role_for`

The AWS planner builds one inline `aws.iam.RolePolicy` per identity, with statements derived from `identity.permissions × wirings`:

```python
@dataclass(frozen=True)
class PlannedRole:
    """Result of `iam_role_for`. Either a freshly-created role or the
    ARN of an existing one, plus the inline policy attached either way."""

    role: aws.iam.Role | None                 # None when attaching to existing_principal
    role_arn: pulumi.Input[str]               # `.arn` of the new role OR `existing_principal`
    policy: aws.iam.RolePolicy


def iam_role_for(
    identity: RuntimeIdentity,
    wirings_by_target_id: Mapping[str, BackendWiring],
    *,
    ctx: SynthContext[AwsEnvConfig],
) -> PlannedRole:
    """Return the role + policy bundle for one identity.

    The inline policy document is built from:

      Statement = [
        {"Action": iam_action.actions,
         "Effect": "Allow",
         "Resource": iam_action.resource_arn_template.format(slug=...) or "*"}
        for permission in identity.permissions.permissions
        for iam_action in wirings_by_target_id[permission.target].iam_actions
        if iam_action.verb == permission.verb
      ]

    No managed policies. No `*FullAccess`. Per-resource ARN scoping when
    the wiring provides a template.
    """
```

GCP gets the mirror — `service_account_for(...)` emits per-resource `gcp.storage.BucketIAMMember` / `gcp.pubsub.TopicIAMMember` / etc. based on `GcpRoleSpec.scope`.

The `LambdaSynth._build_role` method is reduced to one line: `planned = iam_role_for(identity, wirings, ctx=ctx)` — the Lambda function consumes `planned.role_arn`, the policy attachment is just `planned.policy`. The `IamConfig._DEFAULT_POLICIES` table is **deleted** outright.

---

## §6 — Preflight (`skaal.preflight`)

### §6.1 Module layout

```
skaal/preflight/
├── __init__.py
├── api_requirements.py    # compute_requirements(bound) -> ApiRequirementSet
├── gcp.py                 # enable_apis(bound, env)
├── aws.py                 # preflight(bound, env) -> PreflightReport
└── docker.py              # ensure_registry_auth(env) — replaces gcloud subprocess
```

### §6.2 API requirements

Each `BackendWiring` declares its `api_requirements`. `compute_requirements(bound)` unions them deterministically. The CLI calls it once at the start of `_run_pulumi`; the result is stored on `BoundPlan.api_requirements`.

`enable_apis(bound, env)` runs the Service Usage `batchEnable` LRO with a 600 s timeout (was 180 s). The `get_service` checks become one `BatchGetServicesRequest` instead of N round-trips — drops ~8 s of overhead.

### §6.3 AWS preflight

```python
def preflight(bound: BoundPlan, env: Environment) -> PreflightReport:
    """Pre-Pulumi checks for AWS deploys.

    - `sts:GetCallerIdentity` succeeds.
    - The caller can `iam:CreateRole` for every identity Skaal will
      create (skipped when `existing_arn` is set).
    - The caller can `iam:PutRolePolicy` against each `existing_arn`.
    - For each storage backend in the plan: `<service>:Create*` is allowed
      (uses `iam:SimulatePrincipalPolicy`).
    - When Postgres is in the plan: the caller has the RDS service-linked
      role provisioned.

    Returns a typed `PreflightReport` with `findings: tuple[PreflightFinding, ...]`.
    Blocking findings raise `SkaalDeployError`; warnings print and continue.
    """
```

This is the typed home for the kind of grants the team has had to add in commits `13b866c`, `e0eccee`, etc. The preflight catches them before `pulumi up` starts.

### §6.4 Docker registry auth

`ensure_registry_auth(env)` replaces the `gcloud auth configure-docker` subprocess with a Python-side credential helper using `google.auth.default()` (GCP) or the existing `aws.ecr.get_authorization_token_output` (AWS). No more dependency on the `gcloud` CLI being installed.

---

## §7 — Build pipeline (`skaal.deploy.build`)

### §7.1 Pre-baked base images

`skaal/deploy/runtime-image/` ships base Dockerfiles per `(target, python_version, extras)` triple. The release pipeline builds them once per Skaal version and pushes to a public registry. Per-resource Dockerfiles become:

```dockerfile
FROM ghcr.io/elouen-ginat/skaal/runtime-aws-py311:0.4.0-alpha.N
COPY user_pkg/ /var/task/user_pkg/
COPY handler.py bootstrap.py runtime_bindings.json /var/task/
CMD ["python", "-m", "awslambdaric", "handler.app"]
```

Build time per artefact drops from ~80 s to ~5 s. Network pull becomes the only cost.

`--dev` mode keeps the slow path (must install local Skaal checkout).

### §7.2 Shared layer for every compute kind

Today only `FUNCTION` kind shares (via `_shared_artifact`). After §7.2 every compute kind shares the same base image; the per-resource layer just changes `handler.py`. `plan_artefacts(bound)` groups by handler-template fingerprint, not by kind.

13 compute resources → 4 thin layers on one base image (down from 13 from-scratch image builds).

### §7.3 Parallel synth dispatch

The two-pass `synthesize_stack` becomes a DAG walk driven by inferred permissions:

```python
def synthesize_stack(bound: BoundPlan, env: Environment, build_dir: Path) -> dict[str, SynthResult]:
    target = get_target(env.target)
    target_config = target.config_for(env)
    graph = _dependency_graph(bound)              # Topo levels from permissions
    peers: dict[str, SynthResult] = {}
    for level in graph.levels():
        for resource in level:
            ...                                   # Pulumi parallelises within a level
```

`_dependency_graph` walks `bound.identities` and reads each identity's `permissions` to build `compute → storage` edges. No more implicit "storage before compute" pass; the graph carries the real constraint.

### §7.4 Aurora Serverless v2 fast path

`AwsEnvConfig.postgres.flavor: Literal["rds_instance", "aurora_serverless_v2"] = "rds_instance"`. With `aurora_serverless_v2`, RDS provisioning drops from ~360 s to ~120 s. Opt-in; non-regression can flip it.

### §7.5 Non-regression session reuse

A new `session_stack` fixture in the non-regression conftest deploys once per session and yields the same stack to every test using it. Gated by `SKAAL_NONREGRESSION_SESSION_REUSE=1`.

---

## §8 — Phased rollout

Phase numbering continues from ADR 042's Phase 8 (GCP deploy + runtime). Phases 9–13 below land sequentially on the working branch; each is reviewable in isolation but the order is load-bearing (later phases consume earlier types).

| Phase | Name | Lands | Exit criterion |
|---|---|---|---|
| 9 ✅ | `skaal.resources` + Python `Environment` | New types replace `inference.model` + `binding.model`; `BackendConfig` deleted; TOML env loaders deleted; `App.env(...)` API lands; `project` required on every Environment | `make test` green; every example app builds `app.env("...")` blocks; `examples/` carries no `skaal.toml` `[env.*]` blocks; `skaal deploy --env prod` reads `app.envs["prod"]` |
| 10 ✅ | Permission inference | `skaal.permissions` package; AST walker on `@app.function`; `PermissionSet` on `Resource.overrides`; method tables for every primitive | Decorator carries no `permissions=` argument by default; `tests/permissions/test_inference.py` covers each primitive's method table; `.native()` falls back with a warning |
| 11 ✅ | `skaal.iam` planner | `LambdaScaffold._build_role` + `CloudRunScaffold._build_iam_bindings` delegate to `iam_role_for` / `service_account_for`; `IamConfig._DEFAULT_POLICIES` deleted; `existing_arn` / `existing_sa` honoured | A deploy emits an inline policy with exactly the inferred actions; deploys with `existing_arn` work without `iam:CreateRole` |
| 12 ✅ | `skaal.preflight` | API enablement + IAM preflight moved out of `cli/deploy_cmd.py`; backend-owned `api_requirements`; gcloud subprocess replaced by Python credential helper | Plugin backend can declare API requirements; preflight catches "caller can't create RDS" before `pulumi up`; no `gcloud` dependency for ADC-only setups |
| 13 | Build pipeline rebuild | Pre-baked base images published; `ArtefactPlan` + parallel synth dispatch + Aurora Serverless v2 option | todo_api deploy ≤ 4 min on AWS, ≤ 5 min on GCP from a clean account with ADC / `aws configure` only |

There is **no cleanup phase** — every phase deletes the legacy surface in the same commit as it introduces the new one. No re-exports, no proxy properties, no deprecation window.

Progress note (2026-05-23): Phase 13 is partially landed on the working branch — published base images (§7.1), shared compute artefact grouping (§7.2), `ArtefactPlan` (§3.7), edge-aware synth ordering groundwork for §7.3, the Aurora Serverless v2 fast path (§7.4), the opt-in non-regression `session_stack` reuse fixture (§7.5), and perf-budget coverage (§9) are in. Phase 10 has also started: `skaal.permissions`, direct-call AST inference for `@app.expose()` across store/blob/channel, relational session, and sibling-function surfaces, `PermissionSet` on `Overrides`, explicit `reads=` / `writes=` / `invokes=` / `admins=` escape hatches, declared `secrets=[...]` permission capture using provider-shaped secret ids, `identity=` metadata capture on function overrides, `suppress=` support, method-table completeness enforcement for the currently inferred primitive surfaces, and edge emission from inferred permissions are landed. Full permissions-driven dispatch still depends on the later `skaal.iam` planner.

Phase 9 is a single large PR (high-context, low-risk because no behavioural change). Phase 10 is the first user-visible behavioural change. Phases 11/12/13 layer on top.

---

## §9 — Tests

- **Phase 9**: `tests/resources/test_resource_graph.py` — pydantic round-trip for every new model; fingerprint stability; `STORAGE_KINDS`/`COMPUTE_KINDS` membership. `tests/binding/test_environment.py` rewritten against the Python `Environment` model (class-keyed `overrides`, `with_(...)` copy semantics, `SecretRef` validation). `tests/cli/test_deploy_cmd.py` exercises the `app.envs["..."]` discovery path; the previous TOML-loader tests are deleted.
- **Phase 10**: `tests/permissions/test_permission_model.py` — `Permission` / `PermissionSet` normalization and grouping; `tests/permissions/test_inference.py` — direct `Store`, `BlobStore`, channel, relational-session, sibling-function, and declared-secret permission capture, nested helper recursion, sync helper inference, `.native()` fallback, and edge emission from inferred permissions; `tests/permissions/test_explicit_overrides.py` — additive explicit `reads=` / `writes=` / `invokes=` / `admins=` support plus inferred-only `suppress=` behavior; `tests/permissions/test_method_table_completeness.py` — every public operation method on the currently inferred primitive surfaces must stay in the closed permission tables. The later identity planner remains a follow-up.
- **Phase 11**: `tests/iam/test_role_planner.py` — each `(verb, backend)` pair emits the documented actions; `existing_arn` attaches policies to the named role; the generated policy document never contains `*FullAccess`. Extends `tests/deploy/test_aws_synth.py` to assert per-resource ARN scoping.
- **Phase 12**: `tests/preflight/test_api_requirements.py` — every backend exposes correct requirements; `compute_requirements(bound)` is deterministic. `tests/preflight/test_aws_preflight.py` mocks STS + IAM-simulate. `tests/cli/test_deploy_cmd.py` shrinks substantially.
- **Phase 13**: `tests/deploy/test_artefact_plan.py` — sharing topology assertion; `tests/deploy/test_program.py` — edge-aware synth ordering and cycle rejection; `tests/perf/test_build_budget.py` (gated by `SKAAL_PERF=1`) — todo_api deploys end-to-end under the 4-minute budget.

The non-regression `deployed_stack` lifecycle stays in place; `session_stack` is added next to it, opt-in.

---

## §10 — Out of scope

- **Cross-account / multi-region deploys.** One identity per resource per environment; multi-account is a future ADR.
- **Custom base-image registries.** §7.1 hardcodes `ghcr.io/elouen-ginat/skaal/...`. Plugin contributors override `AwsEnvConfig.ecr.base_image` (or the GCP equivalent on `ArtifactRegistryConfig`) in their `app.env(...)` call; mirror configuration is a follow-up.
- **VPC / private networking.** Public endpoints only; private networking is ADR 042's carry-over.
- **Workload Identity Federation on GCP.** ADR 042's carry-over.
- **Pulumi state hosting.** Local-state default stays; cloud-state is documented but unchanged.
- **`ADMIN` verb inference.** Schema migrations and ACL changes require explicit declaration — never inferred.
- **Cross-process permission inference.** The AST walker recurses at most 2 levels of in-module helpers. Deeper indirection requires `reads=`/`writes=` declaration.

---

## §11 — Consequences

After Phases 9–13 land:

- **The user writes nothing IAM-related.** The function body says what it does; the framework figures out the rest.
- **Every Environment has a `project`.** AWS and GCP symmetrise; two Skaal apps in the same AWS account no longer collide.
- **Config is plain Python.** Every `LambdaConfig`/`PostgresConfig`/`CloudRunConfig`/etc. instantiation gets IDE autocomplete, type-check, hover docs, refactor-safe field renames. `skaal.toml` is gone; the only TOML left is the two-line `[tool.skaal]` block in `pyproject.toml`.
- **Per-resource IAM is the default.** No `*FullAccess`; the inline policy is exactly the actions the AST walker proved.
- **API enablement is owned by backends.** Plugins declare their own; the CLI orchestrates.
- **One declaration of env-var keys.** Today's three-way drift is impossible — `BackendWiring` is the single source.
- **`skaal deploy` for `todo_api` finishes in ~4 minutes from a clean account.** Pre-baked images, shared layers, parallel synth dispatch.
- **The type surface for the deploy/runtime contract drops to roughly half today's line count.** Three `_STORAGE_KINDS` sets → one. Two `IamConfig`s → none (one declarative `RuntimeIdentity` planner). Five `*ConnectionRef`s → one. Two `PreScaffold`s → one. Two `*Scaffold`s → one. `BackendConfig` → deleted.

The cost is one large Phase-9 PR that touches every consumer of `inference.model` and `binding.model` in a single sweep. That cost is the price for not maintaining a parallel-reality compatibility surface during alpha.

---

## §12 — Update protocol

When each phase lands on the working branch:

- Tick the corresponding row in §8 by editing this ADR (not a separate tracker entry).
- Add a one-line summary at the top of [`notes/redesign-status.md`](../redesign-status.md) under a new `## Phase 9+ — Deploy UX overhaul (ADR 043)` heading.
- The exit criterion for each phase is its row's "Exit criterion" cell — no implicit acceptance.

When all five phases land:

- Promote the entries from §10 into separate ADR placeholders so the deferred work has a home.
- Bump the alpha tag (e.g. `v0.4.0-alpha.N`).
- Sweep `notes/redesign-status.md`'s "Last updated" date.
- Update `examples/` to show the new minimal user-facing surface: every example uses `app.env(...)` instead of `skaal.toml`; no `permissions=` argument; typed sub-configs (`AwsEnvConfig`, `LambdaConfig`, …) appear inline.
