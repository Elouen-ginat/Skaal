# Codebase Minimality Audit

Date: 2026-05-25

Assumption: backward compatibility is not required. Legacy surfaces can be deleted rather than deprecated.

## Scope

This audit focused on three questions:

1. What code appears unused or only kept alive for legacy compatibility?
2. What code is structurally redundant, especially one-line helpers and wrapper layers?
3. What typing practices keep the codebase permissive rather than precise?

The static baseline is clean:

- editor diagnostics: no reported errors
- `uv run mypy skaal`: clean
- `uv run pyright skaal`: clean
- `uv run ruff check skaal tests`: clean

That baseline matters because it means the main reduction work is architectural and typing hygiene, not currently failing checks.

## Summary

The highest-value reductions are:

1. delete the old external-component path entirely
2. delete the orphan deploy component config surface entirely
3. remove the flat legacy settings env-var shim
4. remove `SynthSpec(backends=...)` compatibility
5. collapse clusters of one-line default-factory helpers
6. tighten the runtime and native-client typing seams that currently stay green by relying on `Any`

One additional runtime seam needs a decision: the local in-process channel path looks incomplete and untested, and should either be implemented properly or removed.

## Findings

### 1. External component support looks dead in production code

Confidence: high

Evidence:

- [`Module.attach`](../skaal/module.py#L457) only stores objects in `_components`
- the only write to `_components` is [`self._components[component.name] = component`](../skaal/module.py#L461)
- the only later read is [`describe()` returning the component names](../skaal/module.py#L826)
- the public exports still expose [`ExternalQueue` and `ExternalStorage`](../skaal/__init__.py#L29)
- the implementation lives in [`skaal/components.py`](../skaal/components.py)
- workspace search found no tests using `app.attach(...)` outside the example in that docstring block

Assessment:

This is not part of inference, binding, deploy, or runtime behavior anymore. It is bookkeeping plus public API exposure. Under a no-compat assumption, [`skaal/components.py`](../skaal/components.py), [`Module.attach`](../skaal/module.py#L457), the `_components` field, and the top-level exports can be removed in one cut.

Design-note alignment:

- [`notes/design/032-runtime-deploy-on-bound-plan-implementation-plan.md`](../notes/design/032-runtime-deploy-on-bound-plan-implementation-plan.md#L347) already says this path should be deleted entirely

### 2. The deploy component config type family is effectively orphaned

Confidence: high

Evidence:

- [`ComponentKind`](../skaal/types/deploy.py#L20)
- [`RouteSpec`](../skaal/types/deploy.py#L42)
- [`AuthConfig`](../skaal/types/deploy.py#L51)
- [`RateLimitConfig`](../skaal/types/deploy.py#L59)
- [`GatewayConfig`](../skaal/types/deploy.py#L65)
- [`ScheduleTriggerConfig`](../skaal/types/deploy.py#L84)
- [`ExternalComponentConfig`](../skaal/types/deploy.py#L92)
- [`ExternalStorageConfig`](../skaal/types/deploy.py#L99)
- [`ExternalQueueConfig`](../skaal/types/deploy.py#L104)
- [`ExternalObservabilityConfig`](../skaal/types/deploy.py#L108)
- [`AppRefConfig`](../skaal/types/deploy.py#L112)
- [`ComponentConfig`](../skaal/types/deploy.py#L116)
- all of them are still re-exported from [`skaal/types/__init__.py`](../skaal/types/__init__.py#L20)

Additional inspection:

Searches across `skaal/`, `tests/`, and `docs/` found these types only in their definition/re-export sites and in historical design notes. I found no active production consumers and no test cases building values of these types.

Assessment:

This entire family can be removed, not just `ExternalObservabilityConfig` and `AppRefConfig`. The surviving code is public surface area without runtime value.

### 3. Flat legacy settings env vars still have a dedicated compatibility shim

Confidence: high

Evidence:

- the compatibility map lives in [`settings.py`](../skaal/settings.py#L155)
- it is applied in [`settings.py`](../skaal/settings.py#L175) and [`settings.py`](../skaal/settings.py#L176)
- tests still verify the flat names in [`tests/settings/test_settings.py`](../tests/settings/test_settings.py#L64)
- docs still document them in [`docs/cli-configuration.md`](../docs/cli-configuration.md#L189)
- CLI help strings still advertise them, for example in [`skaal/cli/run_cmd.py`](../skaal/cli/run_cmd.py#L34), [`skaal/cli/plan_cmd.py`](../skaal/cli/plan_cmd.py#L45), and [`skaal/cli/deploy_cmd.py`](../skaal/cli/deploy_cmd.py#L59)

Assessment:

This is a real compatibility layer, not just documentation drift. If legacy support is out of scope, delete `legacy_fields` and keep only the structured `SKAAL_*__*` mapping path. That change also requires removing or rewriting the tests and CLI/docs text that currently promise the flat names.

### 4. `SynthSpec(backends=...)` is a pure compatibility path now

Confidence: high

Evidence:

- the normalization code explicitly calls them legacy backend names in [`skaal/deploy/_protocol.py`](../skaal/deploy/_protocol.py#L228)
- the compatibility branch is introduced by [`raw_backends = normalized_data.pop("backends", None)`](../skaal/deploy/_protocol.py#L283)
- the validation errors still mention both `tokens` and `backends` in [`skaal/deploy/_protocol.py`](../skaal/deploy/_protocol.py#L285) and [`skaal/deploy/_protocol.py`](../skaal/deploy/_protocol.py#L287)
- production synth declarations use `tokens=(...)`
- the only direct users of `backends=` found during inspection are tests in [`tests/deploy/test_protocol.py`](../tests/deploy/test_protocol.py#L23)

Assessment:

This should become token-only. Removing the compatibility branch simplifies the model validator, the error surface, and the tests.

### 5. The local in-process channel path looks incomplete and unvalidated

Confidence: medium

Evidence:

- the backend factory is a stub: [`build_in_process_channel`](../skaal/runtime/local/backends.py#L48) returns [`None`](../skaal/runtime/local/backends.py#L49)
- the channel adapter calls `build_backend(...)` and discards the result in [`skaal/runtime/local/adapters/channel.py`](../skaal/runtime/local/adapters/channel.py#L22)
- channel instances start unwired with [`self._backend: Any | None = None`](../skaal/topic.py#L46)
- the only wiring entrypoint is [`Topic.wire`](../skaal/topic.py#L50)
- [`Topic.send`](../skaal/topic.py#L56) and [`Topic.receive`](../skaal/topic.py#L80) both require a wired backend and raise when none is present
- no local-runtime test coverage exercises channel send/receive in [`tests/runtime/test_local_runtime.py`](../tests/runtime/test_local_runtime.py)

Assessment:

This does not look like a useful minimal seam. It looks like a feature stub. The codebase should either:

1. implement a real in-memory local channel backend and wire it, or
2. delete local channel runtime support until there is a real implementation

For minimization, option 2 is cleaner unless local channels are actively needed.

### 6. There is a large cluster of one-line default-factory helpers that can be collapsed

Confidence: high

Primary cluster:

- [`skaal/runtime/local/runtime.py`](../skaal/runtime/local/runtime.py#L39) through [`skaal/runtime/local/runtime.py`](../skaal/runtime/local/runtime.py#L71) define nine helper functions that only return empty dicts or lists
- those helpers are only used as `default_factory=` targets in [`skaal/runtime/local/runtime.py`](../skaal/runtime/local/runtime.py#L111)

Secondary clusters:

- [`skaal/runtime/_registry.py`](../skaal/runtime/_registry.py#L51) through [`skaal/runtime/_registry.py`](../skaal/runtime/_registry.py#L59)
- [`skaal/binding/registry.py`](../skaal/binding/registry.py#L100)
- [`skaal/types/blob.py`](../skaal/types/blob.py#L7)
- [`skaal/types/relational.py`](../skaal/types/relational.py#L68)
- [`skaal/types/relational.py`](../skaal/types/relational.py#L72)

Additional cleanup:

- [`env_vars`](../skaal/deploy/_protocol.py#L99), [`outputs`](../skaal/deploy/_protocol.py#L100), and [`state`](../skaal/deploy/_protocol.py#L168) use `lambda: cast(..., {})`, where the cast adds no value
- [`display_optional`](../skaal/api/_plan.py#L194) is a one-line wrapper around `value or "-"`

Assessment:

These are low-risk mechanical deletions. They are not the deepest problems in the repo, but they are straightforward wins if the goal is a smaller codebase.

### 7. Clean static checks are being helped by heavy type erasure in runtime glue

Confidence: high

Evidence:

- [`RuntimeAdapterFn`](../skaal/runtime/_registry.py#L31) uses `Any`
- [`RuntimeBackendFactoryContext.target`](../skaal/runtime/_registry.py#L41) is `Any`
- [`RuntimeBackendFactoryFn`](../skaal/runtime/_registry.py#L47) returns `Any`
- every local adapter accepts `target: Any`, for example [`store.py`](../skaal/runtime/local/adapters/store.py#L15), [`relational.py`](../skaal/runtime/local/adapters/relational.py#L15), [`blob.py`](../skaal/runtime/local/adapters/blob.py#L15), and [`channel.py`](../skaal/runtime/local/adapters/channel.py#L15)

Assessment:

This is a typing smell rather than a runtime bug. The runtime registry is flexible, but too much of its surface escapes typing entirely. Tightening it would make later cleanup safer and make dead seams easier to detect.

### 8. Optional native-client protocols are too permissive to carry much type value

Confidence: high

Evidence in [`skaal/backends/_native_types.py`](../skaal/backends/_native_types.py):

- Redis fallback becomes `object` in non-type-checking mode at [`line 23`](../skaal/backends/_native_types.py#L23)
- filesystem protocols use `**kwargs: Any` at [`line 39`](../skaal/backends/_native_types.py#L39)
- asyncpg protocols use `*args: Any -> Any` at [`line 68`](../skaal/backends/_native_types.py#L68)
- DynamoDB methods return `dict[str, Any]` at [`line 88`](../skaal/backends/_native_types.py#L88)
- Firestore methods return `Any` at [`line 106`](../skaal/backends/_native_types.py#L106)
- BigQuery methods accept and return `Any` at [`line 120`](../skaal/backends/_native_types.py#L120)

Assessment:

These protocol shims are useful for optional imports, but they also mean many invalid native-client interactions will type-check. If minimality is the primary goal, keep only the subset of methods Skaal actually calls and type those precisely.

### 9. The Pulumi export normalization layer relies on casts and `Mapping[str, Any]`

Confidence: medium-high

Evidence:

- [`StackMapping = Mapping[str, Any]`](../skaal/api/_where.py#L25)
- cast in `_deployment_resources` at [`line 150`](../skaal/api/_where.py#L150)
- cast in `_tagged_resource_id` at [`line 170`](../skaal/api/_where.py#L170)
- casts in `_coerce_mapping` at [`line 211`](../skaal/api/_where.py#L211) and [`line 213`](../skaal/api/_where.py#L213)
- cast of target preferences at [`line 270`](../skaal/api/_where.py#L270)

Assessment:

This is not broken, but it is another place where the codebase stays green by treating a dynamic boundary as almost completely untyped. If this module stays, it should move toward a narrower normalized shape.

### 10. Documentation and design notes still advertise legacy surfaces that can now be removed

Confidence: high

Evidence:

- flat env vars are documented in [`docs/cli-configuration.md`](../docs/cli-configuration.md#L189)
- redesign notes still describe `ExternalStorage` and `ExternalQueue` as transitional in [`notes/redesign-status.md`](../notes/redesign-status.md#L113)
- design material already expects full deletion in [`notes/design/032-runtime-deploy-on-bound-plan-implementation-plan.md`](../notes/design/032-runtime-deploy-on-bound-plan-implementation-plan.md#L347)

Assessment:

The documentation state supports more aggressive cleanup than the code currently reflects. If the legacy paths are removed, the docs and notes should be updated immediately so the repo stops advertising dead compatibility.

## Recommended Change Plan

### Phase 1: hard deletions with highest confidence

1. Delete [`skaal/components.py`](../skaal/components.py)
2. Delete [`Module.attach`](../skaal/module.py#L457), `_components`, and component reporting from [`Module.describe`](../skaal/module.py#L826)
3. Remove [`ExternalQueue` and `ExternalStorage` exports](../skaal/__init__.py#L118)
4. Delete the full component-config family from [`skaal/types/deploy.py`](../skaal/types/deploy.py#L20)
5. Remove their re-exports from [`skaal/types/__init__.py`](../skaal/types/__init__.py#L20)

Validation:

- run `uv run mypy skaal`
- run `uv run pyright skaal`
- run `uv run ruff check skaal tests`

### Phase 2: remove explicit compatibility shims

1. Delete the flat-name compatibility map in [`skaal/settings.py`](../skaal/settings.py#L155)
2. Remove `SynthSpec(backends=...)` support from [`skaal/deploy/_protocol.py`](../skaal/deploy/_protocol.py#L283)
3. Remove or rewrite tests that exist only for those compatibility paths
4. Rewrite CLI help and docs that still advertise the legacy names

Validation:

- run the settings tests
- run the deploy protocol tests
- re-run the static baseline

### Phase 3: collapse low-risk helper noise

1. replace empty default-factory helper functions with direct factories
2. remove redundant `cast(..., {})` default factories
3. inline trivial wrappers like [`display_optional`](../skaal/api/_plan.py#L194) if they no longer improve readability

Validation:

- re-run the static baseline

### Phase 4: resolve the local channel seam

Choose one:

1. implement a real in-memory local channel backend and add runtime tests, or
2. delete local channel runtime support until there is a real implementation

Given the minimality goal, deletion is the cleaner default unless local channels are an immediate product requirement.

### Phase 5: tighten the most permissive typing seams

1. narrow the runtime registry interfaces in [`skaal/runtime/_registry.py`](../skaal/runtime/_registry.py)
2. reduce `Any` usage in [`skaal/backends/_native_types.py`](../skaal/backends/_native_types.py)
3. introduce a narrower normalized shape in [`skaal/api/_where.py`](../skaal/api/_where.py)

This phase is lower priority for code-size reduction than the deletion phases, but it will make later cleanup safer.

## Quick Win Batch

If the goal is to get visible reduction quickly with low risk, do this batch first:

1. remove `SynthSpec(backends=...)`
2. remove `legacy_fields` from settings
3. delete the component-config family in `skaal/types/deploy.py`
4. collapse the default-factory helpers in `runtime/local/runtime.py`, `runtime/_registry.py`, `types/blob.py`, `types/relational.py`, and `binding/registry.py`

## Final Assessment

The repo is statically clean, but that cleanliness currently hides a meaningful amount of leftover compatibility and transition code.

Under a no-backward-compatibility policy, the strongest conclusion is:

- the old component model should be deleted, not preserved
- the old deploy component config types should be deleted, not trimmed
- the old flat settings env vars should be deleted, not supported in parallel
- the old `SynthSpec(backends=...)` input should be deleted, not normalized forever

The main open design decision is the local channel path. Everything else above is a straightforward reduction candidate.
