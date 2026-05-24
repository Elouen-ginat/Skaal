# Redesign status (ADR 028)

This file is the canonical answer to "where are we in the redesign?" It carries state only — design decisions live in the implementation ADRs (029, 030, …). See [ADR 029](design/029-redesign-foundation-implementation-plan.md) for the update protocol.

**Current alpha:** `v0.4.0a0` declared in `pyproject.toml`; no alpha tag pushed yet.
**Branch:** `claude/plan-redesign-strategy-A5ixu` (de-facto `v0.4.0-alpha` working branch). Promotion/rename to `v0.4.0-alpha` on `origin` is a maintainer action.

## Phase 9+ — Deploy UX overhaul (ADR 043)

- 2026-05-24: Phase 9 deletion sweep — Stage 1 (dependency inversion). The model definitions that previously lived in `skaal.inference.model` and `skaal.binding.model` were merged into a new `skaal.resources._models` module; both legacy modules are now thin re-export shims that import their public names from `_models`. `skaal.resources.__init__` imports the model types from `_models` directly and exposes the ADR-043 canonical names (`Resource`, `BoundResource`, `BoundPlan`) as aliases over the legacy class names. The two `skaal/resources` submodules that previously rode the cycle (`apis.py` imported `Target` from `binding.model`; `kinds.py` imported `ResourceKind` from `inference.model`) now go directly through `_models`, breaking the circular-import chain that the inversion would otherwise have exposed. No consumer-side imports change — the ~90 call sites that read from `skaal.inference.model` / `skaal.binding.model` continue to work via the shims. `make test` (889 pass, 12 skip), `make lint`, and `uv run mypy skaal` (only the preexisting `skaal/secrets/gcp.py:66` error remains) are green. Stages 2+ (rewrite call sites to import from `skaal.resources`; delete the shims; delete `BackendConfig` and the TOML env loaders) follow in separate commits.
- 2026-05-24: Decision 2 (ADR 043 §3) now enforced — a `model_validator` on `Environment` rejects empty `project` for AWS / GCP targets; `Environment.project = ""` is only valid on the local target. The legacy `skaal.toml` loader (`SkaalSettings.synthesize_environment` / `materialize_environment`) gains a `_derive_project(env_name, target, backends)` helper that honours an explicit `[env.<name>].project` first, then falls back to the legacy `[env.<name>.backends.gcp].project` / `[env.<name>.backends.aws].project` field, then to the env name — so existing TOML-only deployments keep loading. `EnvironmentSettings` (the in-memory shape behind `[env.<name>]`) gained an optional `project` field so the loader picks the explicit form when present. 37 existing AWS / GCP `Environment(...)` constructions across the tests, examples, and helper fixtures were updated to pass `project="test"`; one helper fixture (`tests/binding/test_bind.py::_env`) now injects the project automatically for cloud targets. New `tests/resources/test_resource_graph.py::test_environment_requires_project_for_cloud_targets` covers the validator's blocking / passing paths.
- 2026-05-24: Phase 9 foundation landed — the new `skaal.resources` package is the canonical home for the cross-target data shape per ADR 043 §3 (`ConnectionDescriptor`, `BackendWiring`, `IamAction`, `GcpRoleSpec`, `EnvVarKey`, `ApiRequirement` / `ApiRequirementSet`, `Artefact` / `ArtefactPlan`, the `STORAGE_KINDS` / `COMPUTE_KINDS` membership sets, the `SecretRef` / `SecretProvider` / `secret(...)` env-config secret-ref shape (kept under `skaal.resources.secret` to avoid clashing with the runtime `skaal.types.secret.SecretRef`), the `RuntimeOptionValue` alias, and the `_normalize_target_to_id` / `_normalize_backend_to_name` typed-id normalisers). The package also re-exports the existing models under the ADR-043 names (`Resource`, `BoundResource`, `BoundPlan`, `Edge`, `EdgeKind`, `Overrides`, `SchemaRef`, `SourceLocation`, `Blueprint`, `EnvOverride`, `Target`) so new call sites can import the new vocabulary from one package without yet rewriting the inference/binding modules. `Environment` now carries a `project: str = ""` field per ADR 043 Decision 2 (additive — making it required for cloud targets is staged for the follow-up deletion sweep), and `Blueprint` / `Plan` mirror the same field. `App.env(name, **kwargs)` instantiates an `Environment` and stores it in `app.envs`; `App.plan(...)` prefers `app.envs[name]` over the legacy `skaal.toml` loader. New `tests/resources/test_resource_graph.py` covers the typed-id normalisers, env-var key defaults, connection-descriptor round-trip, the `BackendWiring` IAM/GCP unions, `ApiRequirementSet` frozen-mutation guard, the `secret(...)` factory's string/enum accept, `ArtefactPlan` round-trip, the `App.env` happy path + duplicate-name guard, and the `Blueprint`/`Plan` `project` field. The deletion of `skaal.inference.model` / `skaal.binding.model` and the TOML environment loaders is the next commit on this branch.
- 2026-05-24: ADR 043 is in progress; published runtime base images, shared compute artefact grouping, the typed `ArtefactPlan` build view, edge-aware synth ordering in the deploy walker, the Aurora Serverless v2 fast path, the opt-in `session_stack` reuse fixture, and perf-budget coverage are landed. Phase 10 is in with `skaal.permissions`, direct-call permission inference on `@app.expose()` across store/blob/channel, relational session, and sibling-function surfaces, explicit `reads=` / `writes=` / `invokes=` / `admins=` overrides, declared `secrets=[...]` permission capture using provider-shaped secret ids, `identity=` metadata capture on function overrides, `suppress=` support, method-table completeness enforcement for the currently inferred primitive surfaces, and inferred edges on `Blueprint` resources. Phase 11 now includes both target planners: `RuntimeIdentity` / `IdentityOverride`, the closed AWS `IamAction` + GCP `GcpRoleSpec` tables keyed on `(backend, verb)` (`actions_for` / `roles_for` lookups, no `*FullAccess`), `plan_identities(plan)`, `Environment.identities`, `iam_role_for(...)` wired into `LambdaSynth`, and `service_account_for(...)` wired into `CloudRunSynth` so dedicated runtimes share one planned AWS role or GCP service-account bundle per identity across multiple compute resources (including `existing_arn` / `existing_sa` overrides) instead of recreating duplicate principals. Phase 12 now also computes backend-owned deploy API requirements from the registry and uses that union in `skaal.preflight.gcp`, while writing ADC-backed Docker auth for Artifact Registry instead of shelling out to `gcloud auth configure-docker`. AWS preflight (`preflight_aws_target`) landed on the same seam: `sts:GetCallerIdentity`, `iam:CreateRole` (for fresh identities) and `iam:PutRolePolicy` (against each `Environment.identities.existing_arn` pin) simulate via `iam:SimulatePrincipalPolicy`, every storage backend in the plan gets its `<service>:Create*` action probed via the same simulation, and an RDS service-linked-role probe warns when `AWSServiceRoleForRDS` is missing so the first `rds:Create*` call doesn't race the IAM propagation window. Blocking findings raise `SkaalDeployError` with the full punch list; warnings print to the console. The new typed surface (`PreflightFinding`, `PreflightReport`) is exported from `skaal.preflight`. `run_preflight(...)` dispatches AWS / GCP / Local off `env.target`; the GCP-specific test suite moved out of `tests/cli/test_deploy_cmd.py` into `tests/preflight/test_gcp_preflight.py` and the new `tests/preflight/test_aws_preflight.py` covers every blocking + warning code path against an in-memory STS / IAM stub.

---

## Phase 0 — Branch, version, and rename

- **Status:** code work complete; pending maintainer actions for branch promotion and tag push
- **ADR:** [029](design/029-redesign-foundation-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.0`

Checklist:

- [ ] 0.1 `v0.4.0-alpha` branch cut from `main` and pushed with branch protection *(deferred — current work lives on `claude/plan-redesign-strategy-A5ixu`; maintainer to promote)*
- [x] 0.2 `pyproject.toml` version bumped to `0.4.0a0` and description rewritten
- [x] 0.2 `CITATION.cff` version bumped to `0.4.0-alpha`
- [x] 0.3 `README.md` hero, tagline, and how-it-works section rewritten (no "Infrastructure as Constraints")
- [x] 0.3 `docs/index.md` updated to the new pitch
- [ ] 0.3 GitHub repo description updated *(manual maintainer action)*
- [x] 0.3 README `## Status` callout added pointing at this tracker
- [x] 0.4 `CLAUDE.md` constraint-thesis sections trimmed; reference to ADR 028 added
- [x] 0.5 `notes/redesign-status.md` created (this file)
- [ ] Tag `v0.4.0-alpha.0` pushed *(maintainer action after branch promotion)*

## Phase 1 — Delete the constraint product

- **Status:** code deletion complete on `claude/plan-redesign-strategy-A5ixu`; archive tags and `v0.4.0-alpha.1` tag are pending maintainer actions
- **ADR:** [029](design/029-redesign-foundation-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.1`

Checklist:

- [x] 1.1 `skaal/solver/` deleted
- [x] 1.1 `skaal/catalog/` deleted
- [x] 1.1 `catalogs/` deleted
- [x] 1.1 `skaal/types/constraints.py` deleted
- [x] 1.1 `skaal/types/solver.py` deleted
- [x] 1.1 Constraint-type exports removed from `skaal/types/__init__.py`
- [x] 1.1 `skaal/plugins.py` deleted *(the constraint-era plugin system; a new, unrelated entry-point `skaal/plugins.py` layer lands in Phase 4 §4.12 below — naming is reused but the surface is entirely new)*
- [x] 1.1 `skaal/agent.py` deleted *(archive tag `archive/v0.3.x-agent` is a maintainer action — git history preserves the pre-deletion commit)*
- [x] 1.1 `skaal/patterns.py` and `skaal/runtime/engines/` deleted *(archive tag `archive/v0.3.x-patterns` is a maintainer action)*
- [x] 1.1 `skaal/vector.py` deleted; `chroma`/`pgvector` backends deleted *(archive tag `archive/v0.3.x-vector` is a maintainer action)*
- [x] 1.1 `skaal/runtime/mesh_runtime.py`, `skaal/mesh/`, and the top-level `mesh/` Rust crate deleted *(archive tag `archive/v0.3.x-mesh` is a maintainer action)*
- [x] 1.1 Solver/catalog CLI commands deleted (`catalog_cmd.py`, `plan_cmd.py` → stubbed, plus `destroy_cmd.py`, `diff_cmd.py`, `infra_cmd.py`, `stacks_cmd.py` deleted)
- [x] 1.1 Constraint kwargs removed from `@app.storage` and `@app.function` *(the decorator now refuses these kwargs with a standard `TypeError`)*
- [x] 1.1 `@app.handler`, `@app.scale`, `@app.shared` decorators removed
- [x] 1.1 `skaal/components.py` trimmed to `ExternalStorage` + `ExternalQueue` (plus the abstract `ComponentBase` / `ExternalComponent` bases); `APIGateway`, `Route`, `AuthConfig`, `Proxy`, `AppRef`, `ScheduleTrigger`, `ExternalObservability` deleted
- [x] 1.1 `[tool.skaal] extends` and catalog-overlay loaders removed
- [x] 1.2 `@app.compute` renamed to `@app.function`; kwargs trimmed to the resilience-policy subset (`retry`, `circuit_breaker`, `rate_limit`, `bulkhead`)
- [x] 1.3 `skaal/__init__.py` `__all__` re-cut to the Phase 1 subset
- [x] 1.4 `z3-solver`, `langgraph`, catalog entry-points, mesh extra, and vector extras cleaned out of `pyproject.toml`
- [x] 1.4 `[tool.mypy]` `skaal.solver.*` override removed
- [x] 1.5 Shadow test directories deleted (`tests/solver`, `tests/catalog`, `tests/agent`, `tests/mesh`, `tests/deploy`, `tests/runtime`, `tests/api`); surviving tests that reference removed surfaces deleted
- [x] 1.5 Coverage floor temporarily relaxed to 40 in `pyproject.toml` (tracked for restoration in Phase 5)
- [x] 1.6 CI matrix updated: `maturin`/Rust steps removed from `ci.yml` and `docs.yml`; `build-mesh-wheels` / `publish-mesh-pypi` / `publish-mesh-testpypi` jobs deleted from `release.yml` and `create-github-release` no longer waits on them; the `release-pr.yml` version-bumper no longer references `mesh/Cargo.toml`, `mesh/pyproject.toml`, the deleted `skaal/deploy/pulumi/render.py`, the deleted `tests/deploy/test_mesh_artifacts.py`, the `skaal-mesh==` pin, or the root `Cargo.toml` (which was an empty workspace pointing at the deleted `mesh/` crate and is now removed). A tracker-presence step (`test -s notes/redesign-status.md`) was added to the pre-commit job so a deletion regresses CI.
- [x] Exit-criterion grep gate passes: `grep -r "Latency\|Durability\|AccessPattern\|Throughput\|Catalog\|@app\.handler\|@app\.scale\|@app\.shared" skaal/` returns zero hits
- [x] `make lint && make typecheck && make test` green (78 tests pass; mypy clean on 63 source files; ruff clean)
- [ ] Tag `v0.4.0-alpha.1` pushed *(maintainer action)*

Phase 1 made several deletions beyond the table above so the remaining tree could compile cleanly without a partial constraint stack:

- `skaal/plan.py` and the old `skaal/deploy/` surface were deleted; `skaal/api/` was removed in Phase 1 and is now being restored incrementally as thin CLI-parity wrappers on `BoundPlan`-based flows.
- `skaal/runtime/` deleted (Phase 4 rebuilds the local runtime on top of the new bound plan).
- `skaal/cli/migrate/` CLI subgroup deleted (the `skaal/migrate/` engine survives; Phase 6 brings the verbs back).
- `skaal/cli/_utils.py` deleted (its loaders depended on the now-removed `skaal.api` surface).
- `skaal/cli/{plan,build,deploy}_cmd.py` are stubs that exit with a "not yet implemented in 0.4.0-alpha" message so the Phase 1 CI gate (`skaal --help` lists exactly `init`, `run`, `plan`, `build`, `deploy`, `doctor`) is satisfied. The new `doctor` verb prints a minimal toolchain report.
- `SkaalSolverError`, `UnsatisfiableConstraints`, `CatalogError`, and `SkaalPluginError` removed from `skaal.errors` (solver-specific surface).

## Phase 2 — Inference layer (`skaal.inference`)

- **Status:** initial cut landed on `claude/continue-redesign-z5qEy`; follow-ups for `App.mount(path, asgi_app)` reshape, `FunctionRef[P, R]`, `@app.external`, and `Store[T, B]` second-parameter typing are deferred to Phases 2.x / 3 / 4 as scoped in ADR 030
- **ADR:** [030](design/030-inference-layer-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.2`

Checklist:

- [x] 2.1 `skaal/inference/model.py` — `InferredPlan`, `InferredResource`, `Edge`, `EdgeKind`, `SchemaRef`, `SourceLocation`, `ResourceOverrides`, `ResourceKind` (all frozen pydantic, `extra="forbid"`)
- [x] 2.2 `skaal/inference/walk.py` — `infer(app) -> InferredPlan` walking `Module._storage` / `_functions` / `_jobs` / `_channels` / `_schedules` and submodules
- [x] 2.3 `skaal/inference/fingerprint.py` — 16-char SHA-256 fingerprint, byte-stable across resource/edge reorderings
- [x] 2.4 `skaal/inference/asgi.py` — recogniser that emits an `ASGI_SERVICE` resource when `App.mount_asgi` / `mount_wsgi` has been called
- [x] 2.5 `__skaal_inferred__` populated by `@app.storage`, `@app.function`, `@app.job`, `@app.channel`, `@app.schedule` (additive — legacy dunders survive for Phase 4 rewire)
- [x] 2.6 `App.infer() -> InferredPlan` method and `skaal.inference.infer(app)` function form
- [x] 2.7 `skaal/__init__.py` `__all__` extended with `Edge`, `InferredPlan`, `InferredResource`, `ResourceKind`, `ResourceOverrides`, `SchemaRef`, `SourceLocation`, `infer`
- [x] 2.8 Tests under `tests/inference/` — `test_model.py`, `test_fingerprint.py`, `test_walk.py` (26 new tests; full suite 104 pass)
- [x] `make lint && make typecheck && make test` green
- [ ] 2.x `App.mount(path: str, asgi_app: ASGIApplication)` signature reshape *(deferred — paired with Phase 4 runtime rewire)*
- [ ] 2.x `FunctionRef[P, R]` typed return shape on `@app.function` *(deferred — depends on Phase 4 runtime semantics)*
- [ ] 2.x `@app.external` decorator and `ExternalStorage` / `ExternalQueue` reshape *(deferred — needs Phase 3 binding-layer concept of user-supplied connection)*
- [ ] 2.x `Store[T, B]` / `Relational[T, B]` / `BlobStore[B]` / `Channel[T, B]` second generic defaulting to `Backend` *(deferred — depends on Phase 3 `Backend` token tree)*
- [ ] 2.x `pyright --strict skaal/` green *(deferred — Phase 5 owns the strict-typing pass; ADR 030 §"Out of scope" calls this out)*
- [ ] 2.x Legacy `__skaal_storage__` / `__skaal_function__` / `__skaal_schedule__` / `__skaal_channel__` / `__skaal_job__` dunders deleted *(deferred to Phase 4 — they still feed `schedule.py`'s APScheduler wrapper and the `is_blob_model` / `is_relational_model` predicates)*
- [ ] Tag `v0.4.0-alpha.2` pushed *(maintainer action after the deferred 2.x items above complete)*

## Phase 3 — Binding layer and backend registry (`skaal.binding`)

- **Status:** initial cut landed on `claude/continue-theme-redesign-v16Gc`; follow-ups for `Store[T, B]` second generic, `@app.external`, and `relational-oltp`/`relational-analytics` kind refinement are deferred to Phases 3.x / 4 / 6
- **ADR:** [031](design/031-binding-layer-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.3`

Checklist:

- [x] 3.1 `skaal/backends/_base.py` — `Backend[NativeClientT]` base class with `name` / `kinds` / `NativeClient` class vars
- [x] 3.2 `skaal/backends/_tokens.py` — 25 `Backend` subclasses (`Sqlite`, `Postgres`, `Redis`, `DynamoDB`, `Firestore`, `S3`, `Gcs`, `FilesystemBlob`, `InProcessChannel`, `RedisChannel`, `Sqs`, `Pubsub`, `Asyncio`, `Lambda`, `CloudRun`, `Uvicorn`, `ApigwLambda`, `Apscheduler`, `EventBridgeLambda`, `CloudSchedulerCloudRun`, `SqsLambdaWorker`, `CloudTasksCloudRun`, `DotenvSecret`, `AwsSecretsManager`, `GcpSecretManager`) plus an `ALL_TOKENS` tuple for registry consistency checks
- [x] 3.3 `skaal/binding/model.py` — `Target`, `BackendConfig`, `ResourceOverride`, `Environment`, `LockEntry`, `LockFile`, `BoundResource`, `BoundPlan` (all frozen pydantic, `extra="forbid"`)
- [x] 3.4 `skaal/binding/registry.py` — `BackendCapabilities`, `BackendOptions` (permissive Phase 3 base schema), `BackendEntry`, `REGISTRY` tuple, plus `lookup`, `lookup_token`, `tokens_for` accessors and the import-time `_registry_consistency_check`
- [x] 3.5 `skaal/binding/defaults.py` — `DEFAULTS` `Mapping[ResourceKind, Mapping[Target, type[Backend]]]` wrapped in `MappingProxyType`
- [x] 3.6 `skaal/binding/environment.py` — `load_environments`, `load_environment` reading `skaal.toml`; absent file yields `{"local": Environment(name="local", target=LOCAL)}`
- [x] 3.7 `skaal/binding/lock.py` — `load_lock`, `write_lock` round-tripping the nested `[entries.<env>."<resource_id>"]` TOML form
- [x] 3.8 `skaal/binding/bind.py` — pure `bind(plan, env, lock) -> BoundPlan` with the four-branch type-pin / lock / env-override / defaults priority order, plus the `_validate` target+kind check
- [x] 3.9 `skaal.errors` — `TypePinViolation`, `BackendKindMismatch`, `BackendNotAvailableForTarget`, `UnknownBackendError` added as `SkaalConfigError` subclasses
- [x] 3.10 `skaal/__init__.py` `__all__` extended with `Backend`, `BackendCapabilities`, `BackendConfig`, `BackendEntry`, `BoundPlan`, `BoundResource`, `Environment`, `LockEntry`, `LockFile`, `ResourceOverride`, `Target`, `bind`, `load_environment`, `load_environments`, `load_lock`, `write_lock`
- [x] 3.11 Tests under `tests/binding/` — `test_model.py`, `test_defaults.py`, `test_registry.py`, `test_bind.py`, `test_environment.py`, `test_lock.py` (47 new tests; full suite 151 pass)
- [x] `make lint && uv run mypy skaal && pytest` green (151 tests; mypy clean on 77 source files; ruff clean)
- [x] 3.x `Store[T, B]` / `Relational[B]` / `BlobStore[B]` / `Channel[T, B]` backend generic populating `ResourceOverrides.backend` *(`Store`/`BlobStore`/`Channel` landed in Phase 4 §4.4; `Relational[B]` followed on this branch as a single-generic shape — the class body is the row schema, no companion DTO — sitting on `SQLModel` + `Generic[B]` whose `__class_getitem__` stashes `__skaal_backend_pin__` onto the parametrised class. `SQLModelMetaclass` overwrites `__orig_bases__` on subclasses, so the decorator's `_extract_backend_pin` now reads `__skaal_backend_pin__` (MRO-inherited) ahead of the `__orig_bases__` walk used by the other primitives. ADR 028 §6.5 and the implementation ADRs 030 / 031 / 032 were swept to the single-generic form in the follow-up commit.)*
- [ ] 3.x `@app.external` decorator using `Environment.backends` for user-supplied connections *(deferred — Phase 4)*
- [ ] 3.x `relational-oltp` / `relational-analytics` kind refinement *(deferred — Phase 6 owns the bytecode walker that emits the refinement)*
- [ ] 3.x `pyright --strict skaal/binding/` green *(deferred — Phase 5 owns the global strict-typing pass)*
- [ ] 3.x Per-backend public import paths (`from skaal.backends.redis import Redis`) re-exporting from `_tokens.py` *(deferred — Phase 4, alongside the decorator rewire that consumes them)*
- [ ] Tag `v0.4.0-alpha.3` pushed *(maintainer action after the deferred 3.x items above complete)*

## Phase 4 — Runtime/deploy on `BoundPlan`

- **Status:** foundations landed on `claude/continue-redesign-lcaT5` (§4.3, §4.4 partial, §4.5, §4.6, §4.7) and `claude/continue-redesign-0ypyZ` (§4.1, §4.8 partial — `skaal run`). The legacy-dunder sweep (§4.9), `App.mount` alias deletion (§4.6), `skaal plan` rewire (§4.8 partial), and examples mount sweep (§4.11 partial) landed on `claude/continue-redesign-SbweQ`. The deploy-build foundation (§4.2 templating half, §4.8 `skaal build`) landed on `claude/continue-redesign-1u5Bv`. The Pulumi-program synth half of §4.2 (`pulumi_program_for`, per-backend AWS synth modules), `skaal deploy` rewire (§4.8 remainder), the structural refactor that introduced the `DeployTarget` Protocol + typed `AwsConfig`, and the plugin architecture (§4.12 — `skaal.plugins` entry-point layer extending both the deploy and binding registries) all landed on `claude/continue-redesign-typed-vars-VHYzp`. The full examples sweep (§4.11 — type-pinned `Cache(Store[Session, Redis])` in `examples/05_task_dashboard`) and the end-to-end `skaal deploy --env prod` smoke against `examples/todo_api` / `examples/counter` against real AWS are still pending — see the Phase 4 checklist below.
- **ADR:** [032](design/032-runtime-deploy-on-bound-plan-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.4`

Checklist:

- [x] 4.1 `skaal/runtime/` rebuilt on `BoundPlan`: `LocalRuntime.from_bound_plan(bound, app).serve(host, port)`, `dispatch.LOCAL_DISPATCH` keyed by every `ResourceKind`, `wrap_resilience(...)` middleware chain, and adapters for `STORE` (sqlite/redis), `FUNCTION` (resilience-wrapped HTTP routes), `ASGI_SERVICE` (Starlette mounts), `SECRET` (dotenv hydration), `RELATIONAL` (sqlite), `BLOB` (filesystem), `CHANNEL` (in-process pass-through), `SCHEDULE` (APScheduler), and `JOB` (asyncio queue + worker)
- [x] 4.2 `skaal/deploy/` rebuilt with a `DeployTarget` Protocol + `register_target` / `get_target` registry; per-target packages register at import time and expose synth dispatch, stack naming, stack-config, optional-extras, and typed config loading. AWS synth modules (`dynamodb`, `s3`, `secrets`, `postgres`, `redis`, `sqs`, `lambda_fn`, `apigw_lambda`, `eventbridge`, `sqs_worker`) each declare `SPEC: SynthSpec` + `synthesize(ctx)`; `AwsConfig` aggregates typed pydantic configs (`AwsLambdaConfig`, `DynamoDBConfig`, `PostgresConfig`, `RedisConfig`, `S3Config`, `SqsConfig`, `SecretsConfig`, `IamConfig`, `EcrConfig`, `ApiGatewayConfig`, `EventBridgeConfig`) overridable via ``[env.<name>.backends.aws.options.<section>]`` in `skaal.toml`. `pulumi_program_for(bound, env, build_dir)` returns a typed `PulumiProgram` callable, `build_artefacts(...)` and `tags_for(...)` helpers, generic `SynthContext[ConfigT]` / `SynthResult` shapes
- [x] 4.2 Jinja2 templates under `skaal/deploy/templates/aws/` (`Dockerfile.j2`, `handler.py.j2`, `bootstrap.py.j2`, `pyproject.toml.j2` — the Dockerfile installs deps via `uv pip install -r pyproject.toml`)
- [x] 4.3 `BoundPlan.app_fingerprint` + `BoundPlan.bound_fingerprint` fields added; `BoundResource.external` flag added; `bind()` amended to populate both (Phase 3 extension landed in this phase)
- [x] 4.4 Decorator rewire: `Store[T, B]` / `Relational[B]` / `BlobStore[B]` / `Channel[T, B]` backend generic flows into `ResourceOverrides.backend`. `Relational[B]` landed after the other primitives as a single-generic shape — `SQLModelMetaclass` strips `__orig_bases__` from subclasses, so the `Relational` base captures the backend token in `__class_getitem__` (`__skaal_backend_pin__` on the parametrised class, inherited via MRO) and `_extract_backend_pin` reads `__skaal_backend_pin__` ahead of the existing `__orig_bases__` walk. The class body is the row schema; the row-DTO `T` from ADR 028 §6.5.1's two-generic example was dropped to avoid duplicating field declarations.
- [x] 4.4 `@app.external(name=...)` decorator added, requiring a type-pinned second generic
- [x] 4.5 Per-backend public import paths (`from skaal.backends.redis import Redis`) — 25 thin re-export modules (24 new + `RedisChannel` re-exported alongside the existing `RedisStreamChannel` impl)
- [x] 4.6 `App.mount(path: str, asgi_app: ASGIApplication)` is now the canonical surface; `mount_asgi` / `mount_wsgi` deleted along with the `_asgi_app` / `_wsgi_app` recogniser branch; WSGI users wrap with `WSGIMiddleware` at the call site. The inference recogniser walks `app._asgi_path_mounts` only.
- [x] 4.7 `FunctionRef[P, R]` typed return shape added; the decorator now carries `__skaal_inferred__` directly on the ref so consumers no longer rely on attribute forwarding for the inference contract.
- [x] 4.8 `skaal run`, `skaal plan <module:attr>`, `skaal build`, and `skaal deploy` are wired against `infer → bind`; `skaal deploy` drives `pulumi.automation.create_or_select_stack(...).up(...)` against `pulumi_program_for(...)` and writes pinned bindings into `skaal.lock` on success (the plan-as-diff form is Phase 6)
- [x] 4.9 Legacy dunder deletion: every read and write of `__skaal_storage__`, `__skaal_function__`, `__skaal_schedule__`, `__skaal_channel__`, `__skaal_job__`, `__skaal_secrets__` removed from `skaal/`; resilience policies and schedule triggers ride on `ResourceOverrides.resilience` / `.trigger` via `skaal.inference.runtime_meta` encode/decode helpers; `skaal.schedule.create_async_scheduler` (the last legacy reader) deleted. A `tests/typing/test_legacy_dunders_gone.py` grep gate prevents reintroduction.
- [x] 4.10 Tests for the Phase 4 foundations: `tests/decorators/test_backend_pin.py`, `tests/decorators/test_external.py`, `tests/decorators/test_function_ref.py`, `tests/inference/test_mount.py`, `tests/binding/test_phase4_extensions.py`, `tests/backends/test_token_reexports.py`, `tests/runtime/test_dispatch.py`, `tests/runtime/test_local_runtime.py`, `tests/runtime/test_middleware.py`, `tests/cli/test_plan_cmd.py`, `tests/cli/test_build_cmd.py`, `tests/cli/test_load_types.py`, `tests/cli/test_deploy_cmd.py`, `tests/deploy/test_build.py`, `tests/deploy/test_models.py`, `tests/deploy/test_tags.py`, `tests/deploy/test_program.py`, `tests/deploy/test_aws_dispatch.py`, `tests/deploy/test_aws_synth.py` (synth tests are gated on `pulumi.runtime.set_mocks`), `tests/plugins/test_plugin_loader.py`, `tests/plugins/test_late_synth_registration.py`, `tests/typing/test_legacy_dunders_gone.py` (full suite 318 pass; pulumi-dependent tests skip when the `deploy,aws` extras aren't installed)
- [x] 4.11 Examples switched from `mount_asgi` / `mount_wsgi` to `app.mount("/", asgi_app)` (`session_cache`, `02_todo_api`, `03_dash_app`, `05_task_dashboard`, `06_fastapi_streaming`, `07_file_upload_api`); legacy constraint kwargs (`read_latency`, `durability`, `access_pattern`, `retention`) stripped from `examples/01_hello_world`, `examples/07_file_upload_api`, `examples/session_cache`, and `examples/team_directory`; the type-pinned `Store[T, Redis]` demonstration landed in `examples/session_cache.py` (originally scoped to `05_task_dashboard`, but that example still depends on Phase 1-deleted surfaces — `VectorStore`, `Agent`, `EventLog`, `Saga`, `Durability`, `Persistent`, `Scale`, `ScaleStrategy`, `@handler` — and is left for the Phase 7 examples/docs rewrite). `Sessions` and `Tokens` declare `Store[SessionRecord, Redis]` / `Store[TokenRecord, Redis]`, which flows through inference as `ResourceOverrides.backend == "redis"` and survives binding against both `local` and `aws` targets (`pinned=True` on the `BoundResource`). Class-level TTL is set via the `__skaal_default_ttl_seconds__` ClassVar (no decorator kwarg) and per-call overrides on `Sessions.set(..., ttl="45m")` still work. The broken `03_dash_app`, `05_task_dashboard`, `04_mesh_counter`, and `mesh_counter` examples are still on disk untouched.
- [x] 4.12 Plugin architecture (`skaal.plugins`) — beyond ADR 032's original Phase 4 scope, anticipates the third-party `BackendProtocol` deferred to v0.5 in ADR 028 §10.5. `SkaalPlugin` runtime-checkable Protocol exposed via the `[project.entry-points."skaal.plugins"]` entry-point group; `PluginRegistry` contribution surface (`add_target`, `add_synth`, `add_backend`); `load_plugins()` walks entry points lazily on first `get_target(...)` / `lookup(...)` / `tokens_for(...)`. `BaseDeployTarget.register_synth(synth)` permits late synth registration; `skaal.binding.registry.register_backend(entry)` permits late `BackendEntry` registration with idempotent same-token re-add and clear conflict-on-name semantics. Broken plugins log a warning and are skipped; Skaal's own boot never breaks on a third-party failure.
- [x] 4.13 Synth class hierarchy — each synth contribution is now a `SynthModule[ConfigT]` subclass (generic over the target's `TargetConfig`) declaring `SPEC: ClassVar[SynthSpec]` and implementing `synthesize(ctx)`. `BaseDeployTarget.from_classes(...)` instantiates each class once and assembles the dispatch. The four Lambda-shaped AWS synths (`PlainLambdaSynth`, `ApigwLambdaSynth`, `EventBridgeLambdaSynth`, `SqsWorkerSynth`) inherit from `LambdaSynth`, an abstract base that owns the ECR + image + IAM + log group + function scaffold; subclasses now override `_pre_scaffold(ctx)` (rare — `SqsWorkerSynth` is the only one), `_event_source(ctx, scaffold, pre)`, `_env_vars(ctx, scaffold, pre)`, `_timeout_s(ctx)`, or `_memory_mb(ctx)` instead of re-implementing the boilerplate. The `PreScaffold` dataclass (`resources` / `env_vars` / subclass-defined `payload`) carries cross-hook state for synths that need a resource available before the Lambda is constructed. `register_synth(synth: SynthModule[Any])` is part of the `DeployTarget` Protocol so plugin code typechecks cleanly. `PluginRegistry.add_synth(target, cls_or_instance)` accepts either a `SynthModule` subclass or an instance, so third-party plugins inherit the same contract.
- [x] 4.14 Runtime target registry and target-first packages — the runtime side now mirrors deploy's extensibility model: `skaal.runtime._registry` owns named runtime-target lookup, built-in `local` and `aws` targets register adapters/wirers/backend factories, and `skaal.plugins.PluginRegistry` exposes runtime contribution hooks (`add_runtime_target`, `add_runtime_adapter`, `add_runtime_binding_wirer`, `add_runtime_backend_factory`). `skaal.runtime.local.dispatch` resolves local adapters through the registry, and the runtime package is now physically organised by target (`skaal.runtime.local`, `skaal.runtime.aws`) rather than by legacy shared shim modules. See [ADR 041](design/041-runtime-target-registry-and-facades.md).
- [x] Exit-criterion grep gate: `grep -r "__skaal_storage__\|__skaal_function__\|__skaal_schedule__\|__skaal_channel__\|__skaal_job__" skaal/` returns zero hits
- [x] `skaal run` boots `examples/todo_api` against a `local` environment and serves HTTP on `localhost:8000` — verified end-to-end: `POST /todos`, `GET /todos`, `GET /todos/{id}`, `POST /todos/{id}/comments`, `GET /todos/{id}/comments`, and `DELETE /todos/{id}` all return the expected JSON, with the SQLite-backed KV store and the SQLAlchemy-backed relational session both persisting state inside one run. `examples/counter` is also runnable. Two bugs fixed along the way: the indirect `examples/todo_api.py` loader now registers the spec module in `sys.modules` (pydantic forward-reference resolution requires it), and the `RELATIONAL` adapter now calls `wire_relational_model(target, backend)` so `open_relational_session(Comments)` finds the wired backend instead of raising `NotImplementedError`.
- [ ] `skaal deploy --env prod` (target `aws`) provisions resources for `examples/todo_api` and `examples/counter` with `skaal:*` tags
- [x] `uv run ruff check && uv run mypy skaal && uv run pytest` green (331 tests; mypy clean on 139 source files; ruff clean)
- [ ] Tag `v0.4.0-alpha.4` pushed *(maintainer action)*

## Phase 5 — Typing contract and `skaal stubs`

- **Status:** Phase 5a foundations landed on `claude/redesign-phase-5-jBYV6`; Phase 5b (`pyright --strict` zero-error sweep, full `.native()` typing, coverage-floor restore) is a follow-up on the same branch
- **ADR:** [033](design/033-typing-contract-and-stubs-implementation-plan.md)
- **Target alpha tag:** `v0.4.0-alpha.5`

Phase 5a checklist:

- [x] 5.1 `skaal/stubs/` package — `manifest.py` (`StubManifest`, `StubResourceRef` frozen pydantic with `extra="forbid"`, ISO-8601 `generated_at`, byte-stable `fingerprint_payload()` excluding timestamp + framework version), `emit.py` (`emit_stubs(*, app, out_dir, package_name) -> Path`, `discover_app(source) -> App` accepting either a filesystem path or `module:attribute`, kind-bucketed `.pyi` files plus `__init__.pyi` re-export index, `py.typed` PEP 561 marker, `_manifest.json` metadata)
- [x] 5.2 `skaal stubs --from <src> --to <out> [--as <pkg>]` CLI verb registered in `skaal.cli.main` after `deploy` and before `doctor`; rejects invalid identifiers and mismatched-package re-runs with `StubEmitError` → `typer.BadParameter`
- [x] 5.3 `tests/stubs/` — `test_manifest.py` (round-trip, forbid-extras, fingerprint stability), `test_emit.py` (layout, re-export, `ast.parse` of every `.pyi`, idempotency, mismatched-package rejection, module-attribute discovery), `test_cli.py` (CliRunner smoke + `--as` default + invalid-source rejection)
- [x] 5.4 `tests/typing/` — `test_no_string_backend.py` (parametrised grep gate over `skaal/` + `examples/` excluding `binding`/`inference`/`stubs` carriers), `test_no_any_leaks.py` (`__all__` walk, documented exception set for `.native()` Phase 5a `Any` returns + `Module.attach`/`Module.invoke` extension hooks), `test_reveal_types.py` (parametrised `pyright --outputjson` subprocess assertions, skipped when pyright is off-PATH)
- [x] 5.5 `@function` decorator return type tightened to `Callable[[Callable[P, R]], FunctionRef[P, R]]`; `FunctionRef.__call__` returns `R` instead of `Any` so the ParamSpec / TypeVar flow through the decoration end-to-end
- [x] 5.6 `.native()` async method on `Store` / `BlobStore` / `Relational` (classmethod) and `Channel` (instance method); unwraps `backend.native()` when defined, falls back to the backend object itself; raises `NotImplementedError` on un-wired primitives
- [x] 5.7 `pyrightconfig.json` at the repo root — `strict: ["skaal"]`, `include: ["skaal", "tests/typing"]`, `ignore` list covering ten optional-extras-dependent modules (`skaal/deploy/aws`, `skaal/secrets/{aws,gcp}.py`, `skaal/runtime/local.py`, `skaal/types/cli.py`, five `skaal/backends/*_backend.py` modules)
- [x] 5.8 `make pyright` target wired through `uv run pyright`; `pyright>=1.1.408` added to the `typecheck` dependency group; advisory `pyright` job added to `ci.yml` (`continue-on-error: true` until 5b lands the strict-clean sweep)
- [x] 5.9 `notes/redesign-status.md` updated with Phase 5a progress

Phase 5b checklist:

- [x] 5b.1 `pyright` reports zero errors across the strict-typing surface (`skaal/` + `tests/typing/`). The `pyrightconfig.json` `ignore` list shrank from 14 modules to 5 (alembic-driven `skaal/migrate/{engine,relational}.py`, fsspec-driven `skaal/backends/{fsspec_blob_backend,file_blob_backend}.py`, watchfiles-driven `skaal/cli/_reload.py`); every remaining file in `skaal/` passes the strict report-rule set (`reportUnknownVariableType`, `reportUnknownMemberType`, `reportUnknownArgumentType`, `reportUnknownParameterType`, `reportMissingTypeArgument`, `reportUnnecessaryIsInstance`, `reportUnnecessaryComparison`, `reportUnusedImport`, `reportUnsupportedDunderAll`, `reportCallIssue`, `reportArgumentType`, `reportReturnType`, `reportGeneralTypeIssues`, `reportAttributeAccessIssue`, `reportMissingParameterType`, `reportMissingImports`). The pyrightconfig is now an explicit per-rule severity map (not the `strict: [...]` array form) so `reportPrivateUsage` / `reportUnusedFunction` / `reportConstantRedefinition` / `reportMissingTypeStubs` can be loosened while every other report stays at `error`.
- [x] 5b.2 `.native()` runtime contract on `Store` / `BlobStore` / `Relational` / `Channel` consolidated into `skaal._native.resolve_native(backend)` — shared helper that callable-detects the backend's `.native` attribute, awaits if it's a coroutine, else returns the backend itself. The §6.13.3 row "`.native()` exists on every primitive" landed in `tests/typing/test_reveal_types.py`. The per-token return-type narrowing (`Store[Session, Redis].native()` reveals `redis.asyncio.Redis`, etc.) is deferred to a future polish PR once each `Backend` token gains a `NativeClient: type[ConcreteSDK]` declaration; the runtime is in place and `Any`-typed for now.
- [x] 5b.3 Coverage floor restored in `pyproject.toml` `[tool.coverage.report].fail_under` from `40` back to `60`. With `dev` + `runtime` + `deploy` + `aws` + `fastapi` extras installed, coverage reaches **63.33%** (well above the floor); CI's test matrix now installs the same extras so the gate runs against the deployed-surface configuration. A new `tests/test_native_helper.py` suite covers the four shapes of the `resolve_native(...)` helper.
- [x] 5b.4 `continue-on-error: true` dropped from the CI `pyright` job; the `Pyright (advisory)` step renamed to `Pyright` and is now a blocking gate. The `typecheck` dependency group's `pyright>=1.1.408` install carries across to CI.
- [x] 5b.5 `tests/typing/test_reveal_types.py` extended with the `.native()` `reveal_type` probe (asserts the method exists on both pinned and un-pinned classes; the per-token concrete-SDK narrowing is the deferred polish noted above).
- [ ] Tag `v0.4.0-alpha.5` pushed *(maintainer action)*

## Phase 6 — `skaal plan` diff, `map`, `where`, `trace`, PR-comment action

- **Status:** code work complete on `copilot/continue-redesign-implementation-again`; only the alpha tag push remains a maintainer action
- **ADR:** planned 034
- **Target alpha tag:** `v0.4.0-alpha.6`

Checklist:

- [x] `skaal plan` diffs the current `BoundPlan` against `skaal.lock` for deployable resources and reports create/update/delete rows
- [x] `skaal map` prints the source → resource tree for an environment and emits `.skaal/map.json`
- [x] `skaal trace <log-line-or-resource-id>` resolves back to source
- [x] `skaal.api` provides strongly typed Python equivalents for the landed CLI surfaces (`init`, `run`, `plan`, `map`, `where`, `trace`, `build`, `deploy`, `stubs`, `doctor`)
- [x] `skaal where <resource>` resolves a deployed resource to its cloud-console URL
- [x] GitHub Action posts the rendered infra diff as a sticky PR comment
- [ ] Tag `v0.4.0-alpha.6` pushed *(maintainer action)*

## Phase 7 — Docs, examples, migration guide; cut `v0.4.0`

- **Status:** ADR 035 landed (`5e0d1fa`). §7.1 examples sweep complete (`473f84a`) except for `examples/bigquery_sales/` (deferred — needs a `BigQuery` `Backend` token). The §7.2 docs page-by-page prose rewrite landed (`dba2814`) — every page under `docs/` (landing, getting-started, how-it-works, concepts, when-to-use, comparison, faq, http, cli, cli-configuration, platform-features, whats-new, examples, and the tutorials + reference subtrees) was rewritten against the code-first vocabulary; all sixteen constraint-era tokens are now hard-enforced absent from `docs/` via `tests/docs/test_no_constraint_word.py`. §7.3 (`mkdocs.yml`) and §7.7 (grep gate) landed in the same mechanical-scrub slice. The §7.4 README final pass replaced the "alpha redesign in progress" callout with a `0.4.0-alpha` badge and rewrote the hero, install snippet, and "how it works" sections against the current surface. §7.5 `tests/smoke/` scaffolding shipped — `conftest.py` (`requires_aws_gate()` / `requires_bigquery_gate()`), `test_todo_api_aws.py` (Decision 4: `SKAAL_RUN_AWS_SMOKE=1` gate, 300-second timing assertion, Pulumi automation teardown, post-destroy plan-diff round-trip), and `test_bigquery_sales.py` (Decision 3: dual env-var gate, auto-skip with a clear reason until both the `BigQuery` token and `examples/bigquery_sales/` land). §7.6 widened `pyrightconfig.json` `include` to cover `examples/` and pushed the typing debt out of every surviving example (`uv run pyright examples/` is zero errors). Outstanding: `examples/bigquery_sales/` + the `BigQuery` backend token (§7.1 leftover that gates §7.9 + §7.8 maintainer smokes), the Decision 4 + Decision 3 maintainer-run smokes, the archive / alpha tag pushes, the version bump (`0.4.0a0` → `0.4.0`), the squash-merge to `main`, and the `v0.4.0` tag.
- **ADR:** [035](design/035-docs-examples-and-v040-cut-implementation-plan.md)
- **Target release tag:** `v0.4.0` (on `main`, after squash-merge from `v0.4.0-alpha`)

Checklist:

- [x] 7.1 Examples sweep complete (`03_dash_app`, `04_mesh_counter`, `05_task_dashboard`, `mesh_counter/`, `fastapi_streaming.py`, `file_upload_api.py` deleted; surviving examples renamed to drop the digit prefix; `tests/examples/test_imports.py` collection gate added). `examples/bigquery_sales/` deferred until a `BigQuery` backend token is registered.
- [x] 7.2 Docs rewrite — mechanical scrubs (`catalogs.md` deleted, `001-infrastructure-as-constraints.md` archived under `notes/design/_archive/`, `docs/design/` / `docs/design_system/` / `docs/preview/` removed, live design assets consolidated under `docs/assets/`, `python-api-patterns.md` deleted, `python-api-data.md` `skaal.vector` reference dropped, broken cross-references in `faq.md` / `platform-features.md` repaired) and the Decision 1 page-by-page prose rewrite (`dba2814`) both landed; every page under `docs/` (landing, getting-started, how-it-works, concepts, when-to-use, comparison, faq, http, cli, cli-configuration, platform-features, whats-new, examples, tutorials, reference) is on the code-first vocabulary. The four previously-`xfail` tokens (`constraint`, `Constraint`, `Latency`, `VectorStore`) flipped to hard-enforced in `tests/docs/test_no_constraint_word.py` in the same commit; `mkdocs build --strict` stays green.
- [x] 7.3 `mkdocs.yml` rewritten (`site_description`, `footer_tagline`, nav, header links, footer groups, Z3 resources link)
- [x] 7.4 `README.md` final pass — "alpha redesign in progress" callout replaced with a `0.4.0-alpha` badge + a normal status paragraph pointing at the tracker; hero, install snippet, "how it works" steps, and the type-pin example rewritten against the current surface (`Store[T, B]`, `Table`, `Topic[T]`, `BlobStore`, the `Redis` token from `skaal.backends.redis`).
- [x] 7.5 Smoke tests landed under `tests/smoke/` — `conftest.py` exposes `requires_aws_gate()` + `requires_bigquery_gate()` helpers; `test_todo_api_aws.py` implements ADR 035 Decision 4 (`SKAAL_RUN_AWS_SMOKE=1` gate, copies `examples/todo_api/` + a minimal `skaal.toml` into a tempdir, runs `skaal deploy --env prod`, asserts the wall-clock is under the 300-second ADR 028 §12 criterion 9 budget, exercises `POST /todos` + `GET /todos` against the deployed API Gateway URL, tears the stack down via `pulumi.automation`, and asserts the post-destroy `skaal plan` reports the lock-vs-empty delta); `test_bigquery_sales.py` implements ADR 035 Decision 3 (`SKAAL_RUN_BIGQUERY_SMOKE=1` + `GOOGLE_APPLICATION_CREDENTIALS` dual gate, auto-skips with a clear reason until both the `skaal.backends.bigquery` token and `examples/bigquery_sales/` land — the two §7.1 leftovers). Both files collect under default `pytest tests/` runs and skip without the env vars.
- [x] 7.6 `pyright --strict` extended to `examples/` — `pyrightconfig.json` `include` widened to `["skaal", "tests/typing", "examples"]`; the bare-`dict` returns, `default_factory=list` / `default_factory=PydanticField(default_factory=list)` pydantic-field idioms, SQLModel `__tablename__` `Literal` / `declared_attr` clash, and the `order_by(Comments.id)` `int | None` argument issue were all swept across `examples/counter.py`, `examples/hello_world/`, `examples/session_cache.py`, `examples/team_directory.py`, `examples/todo_api/`, `examples/fastapi_streaming/`, and `examples/file_upload_api/` (the last two were already clean). Two empty digit-prefix directories (`examples/01_quickstart/`, `examples/02_storage_tour/`) left over from the §7.1 sweep were removed. `uv run pyright examples/` reports zero errors.
- [x] 7.7 `tests/docs/test_no_constraint_word.py` grep gate landed — all sixteen tokens hard-enforced (the four `xfail strict=True` rows flipped to plain `parametrize` entries in the same commit that landed §7.2)
- [ ] 7.8 Decision 4 AWS smoke run by a maintainer; timing recorded in `docs/whats-new.md`
- [ ] 7.9 Decision 3 BigQuery smoke run by a maintainer; result recorded in `docs/whats-new.md`
- [ ] 7.10 Archive tags pushed
- [ ] 7.11 Alpha tags pushed (`v0.4.0-alpha.0` through `v0.4.0-alpha.6` ticked or explicitly declined)
- [ ] 7.12 `pyproject.toml` + `CITATION.cff` bumped to `0.4.0`
- [ ] 7.13 Squash-merge `v0.4.0-alpha` → `main`
- [ ] 7.14 `v0.4.0` tag pushed; `release.yml` publishes to PyPI; GitHub release notes drafted
- [ ] 7.15 Tracker footer updated to "Redesign complete — `v0.4.0` released on `<date>`"

## Phase 8 — GCP deploy + runtime target, BigQuery backend (ADR 042)

- **Status:** code work complete on `redesign`. ADR 042 landed; the `BigQuery` typed `Backend` token is registered (targets `local` + `gcp`, kind `relational`, non-default — `Postgres` remains the GCP default for `relational`); `skaal/deploy/gcp/` ships a full `DeployTarget` mirror of `skaal/deploy/aws/` (typed `GcpConfig` with 13 sub-config sections, `CloudRunSynth` abstract base mirroring `LambdaSynth`, nine concrete synth modules covering `firestore` / `gcs` / `pubsub` / `gcp-secret-manager` / `postgres` (Cloud SQL) / `bigquery` / `cloud-run` (function + asgi) / `cloud-scheduler-run` / `cloud-tasks-run`, Jinja2 templates under `skaal/deploy/templates/gcp/` rendering a Starlette-on-Uvicorn server image instead of a Lambda handler); `skaal/runtime/gcp/` ships the cold-start mirror of `skaal/runtime/aws/` (typed runtime target registration, backend factories for Firestore / GCS / Cloud SQL Postgres / BigQuery / Pub/Sub, `wire_app_from_environment` reading the GCP env-var schema, GCP Secret Manager cold-start resolver); the local runtime accepts the `bigquery` backend name so `Table[BigQuery]` runs locally per `[env.local.backends.bigquery]` (§12.6 requirement); `RuntimeBindingManifest.from_bound_plan` was widened from AWS-only to `aws` + `gcp` with parallel `_connection_for_gcp_resource` env-var mappings; `build_artefacts` accepts `target = gcp` and picks the `skaal[runtime,gcp]` dependency set; `examples/bigquery_sales/` ships a working example exercising the `Sale.native() → bigquery.Client` round-trip with insert + SQL aggregate. **Untested against real GCP** — the §7.9 maintainer smoke is the gate.
- **ADR:** [042](design/042-gcp-deploy-and-runtime-target.md)

Checklist:

- [x] 8.1 `BigQuery` typed `Backend` token added to `skaal/backends/_tokens.py` + `ALL_TOKENS` + `skaal/binding/registry.py`; targets `{local, gcp}` and kind `relational`; non-default (Postgres remains the GCP default).
- [x] 8.2 `skaal/backends/bigquery.py` thin re-export module; `skaal/backends/bigquery_backend.py` runtime backend wrapping `google.cloud.bigquery.Client`; `BigQueryBackend` lazy-loaded from `skaal.backends.__init__`.
- [x] 8.3 `skaal/deploy/gcp/` package — `_target.py`, `_config.py` (13 sub-configs), `_cloud_run.py` (`CloudRunSynth` abstract base + `CloudRunScaffold` + `PreScaffold`), `_where.py` (10 console-URL builders + provider-type constants), `__init__.py` registering `TARGET` at import time.
- [x] 8.4 Nine GCP synth modules: `firestore.py`, `gcs.py`, `pubsub.py`, `secrets.py`, `postgres.py` (Cloud SQL), `bigquery.py`, `cloud_run_fn.py` (FUNCTION + ASGI_SERVICE), `cloud_scheduler.py` (SCHEDULE), `cloud_tasks.py` (JOB).
- [x] 8.5 Jinja2 templates under `skaal/deploy/templates/gcp/` — `Dockerfile.j2` (Cloud Run-compatible uvicorn entry), `handler.py.j2` (Starlette ASGI app mounting `/_skaal/fn/<name>`, `/_skaal/schedule/<name>`, `/_skaal/job/<name>` + the user's ASGI service), `bootstrap.py.j2` (Cloud Run cold-start hooking `skaal.runtime.gcp.wire_app_from_environment`), `pyproject.toml.j2`.
- [x] 8.6 `skaal/deploy/build.py` accepts both `aws` and `gcp` targets; `_default_requirements(target)` switches between `skaal[runtime,aws]` and `skaal[runtime,gcp]`.
- [x] 8.7 `skaal/runtime/models.py` extended — `RuntimeBindingManifest.from_bound_plan` supports `aws` + `gcp`; `_connection_for_gcp_resource` mirrors the AWS env-var convention for every kind.
- [x] 8.8 `skaal/runtime/gcp/` package — `target.py` (runtime target registration + binding wirers for STORE / BLOB / RELATIONAL / CHANNEL), `backends.py` (`build_firestore_store`, `build_gcs_blob`, `build_pubsub_channel`, `build_postgres_relational` (Cloud SQL socket), `build_bigquery_relational`), `bootstrap.py` (cold-start + GCP Secret Manager resolver).
- [x] 8.9 Local runtime accepts the `bigquery` backend (§12.6 requirement) — `build_bigquery_relational` reads `project` + `dataset` from `[env.local.backends.bigquery]` in `skaal.toml`.
- [x] 8.10 `skaal/runtime/_registry.py`'s `_ensure_builtin_targets_loaded` registers the GCP runtime target alongside `local` and `aws`.
- [x] 8.11 Tests: `tests/backends/test_bigquery.py` (token + registry + pin flow), `tests/deploy/test_gcp_dispatch.py` (target registration + every-backend coverage + config overlay + stack config), `tests/deploy/test_gcp_synth.py` (mocked `pulumi.runtime.set_mocks` covering FUNCTION → Cloud Run, STORE → Firestore, BLOB → GCS, CHANNEL → Pub/Sub, RELATIONAL[BigQuery] → BigQuery Dataset), `tests/runtime/test_gcp_target.py` (factory registration + local runtime BigQuery acceptance), `tests/backends/test_token_reexports.py` extended with the BigQuery row.
- [x] 8.12 `examples/bigquery_sales/` ships — `Sale` is `Table[BigQuery]`, `record_sale` does `bigquery.Client.insert_rows_json`, `top_skus` runs a parameterised SQL aggregate. `skaal.toml` documents the `[env.local.backends.bigquery]` overlay.
- [ ] 8.13 Real-GCP smoke run by a maintainer; result recorded in `docs/whats-new.md` (gated by `SKAAL_RUN_BIGQUERY_SMOKE=1` + `GOOGLE_APPLICATION_CREDENTIALS`).

---

## Archive tags

These tags preserve code removed during Phase 1 so it can be resurrected if a future contributor champions it. Pushing the tags is a maintainer action — until then, the pre-deletion commit on `claude/plan-redesign-strategy-A5ixu` is reachable via git history.

- [ ] `archive/v0.3.x-agent` — last commit of `skaal/agent.py`
- [ ] `archive/v0.3.x-patterns` — last commit of `skaal/patterns.py` and `skaal/runtime/engines/`
- [ ] `archive/v0.3.x-vector` — last commit of `skaal/vector.py`
- [ ] `archive/v0.3.x-mesh` — last commit of `skaal/runtime/mesh_runtime.py` and the `mesh/` Rust crate

## Success criteria for `v0.4.0` (from ADR 028 §12)

The redesign is complete when all nine of these are simultaneously true. Tick as each becomes verifiable on the `v0.4.0-alpha` branch.

- [x] `skaal init && skaal run` requires zero arguments and zero config edits *(verified: `examples/todo_api` and `examples/counter` both boot via `skaal run` with no flags; `skaal init` scaffolds a skaal.toml + minimal app.py)*
- [x] `skaal plan --env prod` produces a deterministic diff readable in under 30 seconds *(verified Phase 6 — `skaal plan` reports create/update/delete rows against `skaal.lock`)*
- [ ] `skaal deploy --env prod` writes `skaal.lock` and the next `skaal plan` is empty unless code changed *(maintainer smoke — Phase 7 §7.8 / §7.9)*
- [x] A `Store[T]` in one module is importable, typed, and usable from another module with no codegen step *(verified — the typed primitives have no codegen; the `skaal stubs` verb is opt-in for downstream IDE integration)*
- [x] `pyright --strict` green on `skaal/`, `examples/`, `tests/typing/`; every §6.13.3 `reveal_type` assertion passes *(verified Phase 5b + Phase 7 §7.6)*
- [x] `class Sales(Table[BigQuery], table=True)` plus `await Sales.native()` resolves to `google.cloud.bigquery.Client` in Pylance, runs against real BigQuery locally per `env.local.backends.bigquery`, and a conflicting override fails with `TypePinViolation` at config-load *(BigQuery token + factory + local runtime acceptance landed in Phase 8 / ADR 042; `examples/bigquery_sales/` exercises the round-trip; the `TypePinViolation` is asserted by the existing binding-layer pin-violation tests for every pinned token — BigQuery inherits the same enforcement. Real-GCP smoke pending §7.9. Note: the original §12 wording referenced the two-generic `Relational[Sale, BigQuery]` shape; per Phase 4 §4.4 the public surface is the single-generic `Table[BigQuery]` form.)*
- [x] Opening a PR posts an infra-diff comment automatically *(verified Phase 6)*
- [x] The word "constraint" appears nowhere in user-facing docs, CLI help, or decorator signatures *(verified Phase 7 §7.7 grep gate)*
- [ ] `examples/todo_api` walkthrough deploys to AWS in under 5 minutes from a fresh checkout *(maintainer smoke — Phase 7 §7.8)*
