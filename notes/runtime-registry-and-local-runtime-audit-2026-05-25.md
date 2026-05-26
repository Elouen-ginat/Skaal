# Runtime Registry and Local Runtime Audit

Date: 2026-05-25

## Scope

This pass inspected the runtime target registry, the local in-process runtime,
and the deploy-managed bootstrap layers for AWS and GCP.

Files inspected directly:

- `skaal/runtime/_registry.py`
- `skaal/runtime/__init__.py`
- `skaal/runtime/models.py`
- `skaal/runtime/local/runtime.py`
- `skaal/runtime/local/dispatch.py`
- `skaal/runtime/local/target.py`
- `skaal/runtime/local/backends.py`
- `skaal/runtime/local/adapters/store.py`
- `skaal/runtime/local/adapters/relational.py`
- `skaal/runtime/local/adapters/channel.py`
- `skaal/runtime/local/adapters/schedule.py`
- `skaal/runtime/local/adapters/job.py`
- `skaal/runtime/aws/target.py`
- `skaal/runtime/aws/backends.py`
- `skaal/runtime/aws/bootstrap.py`
- `skaal/runtime/gcp/target.py`
- `skaal/runtime/gcp/backends.py`
- `skaal/runtime/gcp/bootstrap.py`
- `skaal/plugins.py`
- `tests/runtime/test_registry.py`
- `tests/runtime/test_dispatch.py`
- `tests/runtime/test_aws_wiring.py`
- `tests/runtime/test_gcp_target.py`
- `tests/plugins/test_plugin_loader.py`

## Executive Summary

- The runtime layer mirrors deploy's target-registry architecture, but the core
  runtime behavior still depends on rescanning private app registries and
  `__skaal_inferred__` metadata to find live objects.
- The main registry seams are weakly typed: adapters, backend factories, and
  runtime state all traffic in `Any` or `object`.
- The local channel runtime path is incomplete: the backend factory returns
  `None`, and the channel adapter builds the backend and drops the result.
- GCP advertises a `pubsub` runtime backend factory, but the factory is still a
  placeholder that raises `RuntimeWiringError`.
- AWS and GCP bootstrap logic duplicates the same app indexing, target
  resolution, secret resolver scaffolding, and binding wiring patterns.

## Findings

### 1. The registry abstraction is broader than the runtime behavior actually needs

`RuntimeTargetRegistration` owns three mutable tables:

- per-kind adapters for the local runtime
- per-kind binding wirers for deploy-managed runtimes
- per-kind/per-backend backend factories

Lookups always route through module-level singleton state:

- built-ins register via `_ensure_builtin_targets_loaded()`
- plugins register via `load_plugins()`
- `get_runtime_target(...)` is the global entry point for both

That architecture exists, but the concrete runtime code is still target-specific
and imperative. The registry does not remove much code from built-ins; it mostly
adds an indirection layer around them.

The plugin extension path is real, but it is lightly exercised. I found runtime
plugin registration usage in `tests/plugins/test_plugin_loader.py`. I did not
find broader production code depending on dynamic runtime target mutation.

Recommendation:

- decide whether runtime plugin contributions are a core product feature
- if not, stop routing built-in local/AWS/GCP runtime code through a mutable
  global registry
- if yes, keep plugin contributions as an overlay instead of making the built-in
  path depend on the same mutable registration model

### 2. The key runtime seams are still weakly typed

Examples from `skaal/runtime/_registry.py`:

- `RuntimeAdapterFn = Callable[[Any, BoundResource, Any], None]`
- `RuntimeBackendFactoryContext.target: Any`
- `RuntimeBackendFactoryFn = Callable[[RuntimeBackendFactoryContext], Any]`

Examples from the local runtime:

- `RuntimeState.relational_backends: dict[str, object]`
- `RuntimeState.scheduler: object | None`
- `_iter_registered_objects(...) -> list[object]`

Examples from the adapters:

- store and relational adapters use `getattr(backend, "connect", None)` and
  `getattr(backend, "close", None)` instead of a small lifecycle protocol
- target wiring uses `target.wire(...)` with no typed contract at the registry
  seam

The result is that the runtime registry is generic in structure but not very
typed in practice.

Recommendation:

- introduce small explicit protocols for the runtime seams that actually exist
  - wireable resources
  - optional async lifecycle backends
  - invokable function targets
- keep provider-specific backend objects opaque where necessary, but stop using
  `Any` for the runtime control-flow contract itself

### 3. `LocalRuntime` still resolves resources by rescanning app internals

`LocalRuntime.from_bound_plan(...)` calls `_resolve(...)` for each bound
resource. `_resolve(...)` then rescans the app through `_iter_registered_objects(...)`,
which walks private module registries:

- `_storage`
- `_functions`
- `_jobs`
- `_channels`
- `_schedules`
- `_submodules`

and matches on the `__skaal_inferred__` dunder metadata.

This is a strong sign the runtime boundary is not explicit enough:

- object identity is recovered by rediscovering declarations
- private app/module implementation details leak into runtime assembly
- the same work is repeated once per bound resource

The AWS and GCP bootstraps repeat a narrower version of the same idea with
`resource_index_for_app(...)` and `resolve_target(...)`.

Recommendation:

- build one explicit resource-id to live-object index once per app
- use that index in both `LocalRuntime` and cloud bootstraps
- stop making runtime assembly depend on rescanning private registries and
  `__skaal_inferred__` at multiple call sites

### 4. The local dispatch surface is larger than needed

`skaal.runtime.local.dispatch` exports both:

- `dispatch_for(kind)`
- `LOCAL_DISPATCH`, a direct snapshot of `get_runtime_target("local").kind_adapters`

The search results I found for `LOCAL_DISPATCH` were essentially structural:

- `tests/runtime/test_dispatch.py` asserts every `ResourceKind` is present
- `notes/redesign-status.md` references the symbol by name

That is not enough to justify the extra exported state. The runtime itself only
needs `dispatch_for(...)`.

Recommendation:

- delete `LOCAL_DISPATCH`
- update the dispatch test to assert through `dispatch_for(...)`
- avoid exposing registry internals just to support table-shape tests

### 5. Two runtime channel surfaces are still false product area

#### Local in-process channel

`build_in_process_channel(...)` in `skaal/runtime/local/backends.py` returns
`None`.

The matching local channel adapter checks that the backend factory exists,
builds the backend, and then discards the result without wiring anything onto
the channel target.

So the code advertises a local `CHANNEL` backend path without actually creating
one.

#### GCP Pub/Sub runtime wiring

`skaal/runtime/gcp/target.py` registers a `pubsub` backend factory, but
`build_pubsub_channel(...)` is explicitly a placeholder that raises
`RuntimeWiringError`.

I found target-registration coverage in `tests/runtime/test_gcp_target.py`, but
not behavioral coverage for a functioning GCP Pub/Sub runtime backend.

Recommendation:

- either implement these backends now and add behavior tests
- or delete the registered surfaces until the implementations exist

Under a minimal-codebase goal, deleting registered-but-nonfunctional runtime
surface is the better default.

### 6. AWS and GCP duplicate target wiring and bootstrap code nearly line-for-line

Duplication appears in multiple layers.

Target registration:

- both targets register the same four binding wirers
- both targets implement identical `wire_store_binding`, `wire_blob_binding`,
  `wire_relational_binding`, and `wire_channel_binding` wrappers

Bootstrap helpers:

- `wire_app_from_environment(...)`
- `resource_index_for_app(...)`
- `resolve_target(...)`
- `wire_declared_secrets(...)`
- `EnvMappingResolver`
- `run_blocking(...)`

Backend helper families:

- `require_binding(...)`
- `require_env(...)`
- `require_env_var(...)`
- secret-manager JSON payload loading helpers

There are genuine provider differences in the backend constructors. There is no
evidence those common helper shells need to stay duplicated.

Recommendation:

- centralize the shared bootstrap flow in one runtime helper module
- keep only the provider-specific secret resolution and backend constructors in
  AWS/GCP packages
- collapse the four identical binding-wirer wrappers into shared helpers

### 7. There are small but obvious deletion candidates in the local runtime

`skaal/runtime/local/runtime.py` defines a cluster of one-line helper factories
used only as `dataclass(field(default_factory=...))` callables:

- `_relational_backend_map`
- `_job_queue_map`
- `_schedule_list`
- `_invokable_map`
- `_invokable_stream_map`
- `_route_list`
- `_mount_list`
- `_startup_hook_list`
- `_shutdown_hook_list`

These do not encode logic. They can be replaced with direct `dict`, `list`, or
small lambdas where needed.

This is small cleanup, but it is exactly the kind of low-signal scaffolding the
user asked to identify.

### 8. Runtime documentation and exported surface have already drifted

`skaal/runtime/__init__.py` still describes the runtime as a partial skeleton
whose remaining adapters raise `NotImplementedError`.

That no longer matches the actual code. The runtime now has concrete adapter
modules for relational, blob, channel, schedule, and job resources, even if a
subset of those paths is incomplete or weakly typed.

This stale docstring matters because it hides the real cleanup work:

- the problem is not missing adapter modules anymore
- the problem is that some registered runtime paths are incomplete and the
  ownership boundary is too indirect

## Recommended Target State

### Keep

- `LocalRuntime.from_bound_plan(...)` as the local execution entry point
- the `RuntimeBindingManifest` contract for deploy-managed runtimes
- per-provider backend constructor functions where the providers actually differ
- local adapter modules as the per-kind assembly surface

### Delete or Move

- delete `LOCAL_DISPATCH`
- delete the one-line collection factory helpers in `local/runtime.py`
- delete registered runtime backends that are still placeholders or stubs
  unless they are implemented immediately
- move shared bootstrap logic out of `aws/bootstrap.py` and `gcp/bootstrap.py`
- move shared binding-wirer wrappers out of `aws/target.py` and `gcp/target.py`

### Strong decision required

This subsystem also needs one explicit product decision:

1. runtime plugin targets and runtime registry mutation are core extension
   features
2. the product runtime is the built-in local/AWS/GCP stack, and extension can
   be narrowed or removed

The current implementation pays the complexity cost of option 1 while the built-in
path still does most of its work with target-specific imperative code.

## Change Plan

### Phase 1: Delete false surface and dead helpers

1. Delete `LOCAL_DISPATCH` and update `tests/runtime/test_dispatch.py`.
2. Delete the one-line default-factory helpers in `local/runtime.py`.
3. Delete the local `in-process` channel backend registration unless it is
   implemented immediately.
4. Delete the GCP `pubsub` runtime factory registration unless it is
   implemented immediately.
5. Fix the stale `skaal/runtime/__init__.py` docstring.

This is the cheapest reduction and removes the most obviously misleading
runtime surface.

### Phase 2: Centralize runtime object resolution

1. Build one app object index keyed by Skaal resource id.
2. Use it in `LocalRuntime.from_bound_plan(...)` instead of rescanning per
   resource.
3. Reuse the same index in AWS and GCP bootstrap wiring.

This is the boundary fix that unlocks the rest of the cleanup.

### Phase 3: Tighten the runtime typing contract

1. Replace `Any`-based adapter/factory signatures with small protocols for the
   real control-flow seams.
2. Type lifecycle hooks explicitly instead of using `getattr(...)` to discover
   `connect` and `close`.
3. Reduce `object`-typed local runtime registries where the value shapes are
   already known.

### Phase 4: Collapse AWS/GCP duplication

1. Factor shared bootstrap flow into a common helper module.
2. Replace the repeated `wire_*_binding(...)` wrappers with shared helpers.
3. Share the env/binding/secret-loading scaffolding where provider semantics are
   identical.

### Phase 5: Decide whether the runtime registry stays

Choose one of the following.

#### Option A: Keep plugin runtime extension

1. Keep a plugin overlay registry.
2. Stop making built-in targets depend on the same mutable registration path.
3. Type the registry hooks tightly enough that plugin contributions do not force
   `Any` across the whole runtime layer.

#### Option B: Delete the runtime registry

1. Replace built-in runtime target registration with explicit imports and direct
   dispatch/wiring tables.
2. Delete plugin runtime contribution hooks from `PluginRegistry`.
3. Remove the singleton runtime-target registry entirely.

Under the current evidence and the user's no-backcompat constraint, Option B is
the smaller system.

## Bottom Line

The runtime layer has the same pattern as deploy: extension-oriented registry
machinery wrapped around built-in code that is still concrete, imperative, and
only lightly validated by typing. On top of that, it currently advertises at
least two runtime channel surfaces that are not actually implemented.

If the goal is a smaller codebase, the shortest path is:

1. delete the false runtime surfaces and trivial helper clutter
2. centralize live-object resolution once per app
3. collapse duplicated AWS/GCP bootstrap and wiring helpers
4. either isolate plugin extension as a small overlay or delete the runtime
   registry entirely
