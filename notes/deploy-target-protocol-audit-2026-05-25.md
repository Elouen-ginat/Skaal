# Deploy Target/Protocol Audit

Date: 2026-05-25

## Scope

This pass inspected the deploy target, synth protocol, and program-dispatch
boundary that sits between binding output, built-in cloud targets, plugin
registration, and the read-only `skaal where` surface.

Files inspected directly:

- `skaal/deploy/_protocol.py`
- `skaal/deploy/_base_target.py`
- `skaal/deploy/_registry.py`
- `skaal/deploy/program.py`
- `skaal/deploy/aws/__init__.py`
- `skaal/deploy/gcp/__init__.py`
- `skaal/api/_where.py`
- `skaal/plugins.py`
- `tests/deploy/test_protocol.py`
- `tests/deploy/test_program.py`
- `tests/deploy/test_aws_dispatch.py`
- `tests/deploy/test_gcp_dispatch.py`
- `tests/plugins/test_late_synth_registration.py`
- `tests/test_api.py`

## Executive Summary

- The deploy layer currently forces too many concerns through one interface:
  synth lookup, target config, stack naming, plugin mutation, and `skaal where`
  metadata all live on `DeployTarget`.
- Built-in targets are registered through three overlapping mechanisms at the
  same time: global singleton registry, import-time side effects, and lazy
  synth loading inside target objects.
- `SynthSpec(backends=...)` is now a legacy compatibility shim. I only found it
  exercised in `tests/deploy/test_protocol.py`.
- The protocol is nominally typed but the important payload seams still rely on
  `Any`, so the abstraction cost is higher than the typing benefit.
- Most of the mutability appears to exist for plugin late registration. If
  built-in AWS and GCP remain the primary supported targets, the built-in path
  can be made much smaller without preserving the current dynamic shape.

## Findings

### 1. `SynthSpec(backends=...)` is legacy compatibility that can now be removed

`SynthSpec` already derives backend names and resource kinds from backend token
classes. The old name-based surface survives only in the validator that accepts
`backends` and optional `kinds`, normalizes them, and then re-derives the real
metadata.

That logic keeps several obsolete branches alive:

- string backend-name coercion
- `tokens` vs `backends` mutual exclusion
- `kinds` validation against derived token kinds
- the `backends` convenience property existing partly to preserve the older
  mental model

Search results only found `backends=` usage in `tests/deploy/test_protocol.py`.
I did not find built-in synth classes or production call sites still relying on
that input form.

Recommendation:

- make `SynthSpec.tokens` the only accepted declaration form
- delete legacy `backends` input handling
- delete legacy `kinds` input handling
- shrink the protocol tests to the token-only shape the codebase now uses

### 2. `DeployTarget` owns too many unrelated concerns

The current `DeployTarget` protocol includes:

- synth lookup
- plugin synth registration
- target config selection
- stack naming
- stack config emission
- required-extra validation metadata
- `skaal where` console URL resolvers
- `skaal where` provider-type preference order

Those last two items are the strongest ownership smell. `WhereSpec` is not part
of resource synthesis. It is read-only metadata for the API/CLI inspection
surface. Because it lives on `DeployTarget`, `skaal.api._where` has to attempt
target lookup, tolerate import failure, and maintain fallback built-in tables
when optional deploy extras are not installed.

That is a sign the boundary is mixed:

- deploy synthesis needs optional provider SDKs and target-specific synths
- `skaal where` needs stable metadata even when deploy extras are absent

These should not depend on the same runtime registration object.

Recommendation:

- narrow `DeployTarget` to synthesis concerns only
- move `WhereSpec` ownership out of the deploy target protocol
- keep `skaal where` metadata in static per-provider maps or a separate
  read-only registry that does not depend on deploy target importability

### 3. Built-in targets use too many registration mechanisms at once

Today the built-in path works like this:

1. `pulumi_program_for(...)` imports `skaal.deploy.<target>` for side effects
2. that package registers a singleton target in the global registry
3. the target object lazily imports and registers its built-in synth classes on
   first lookup
4. `synthesize_stack(...)` and `_synthesise_level(...)` repeatedly look the
   target up from the registry again

At the same time, `register_target(...)` silently overwrites any existing target
for the same enum value.

That layering exists, but the built-in targets are static. AWS and GCP already
know their synth class lists at code time. For built-ins, the smaller shape is:

- one explicit built-in target object per provider
- one explicit import point that returns that object
- no silent replacement for the built-in registration path

If plugin targets must stay, they can sit on top of a much simpler built-in
base instead of forcing the built-ins through the same mutable path.

### 4. `BaseDeployTarget` is mainly paying for plugin late mutation

`BaseDeployTarget` stores mutable dicts for:

- synth functions
- synth instances
- `where` console URL resolvers
- `where` resource-type preferences

and exposes `register_synth(...)` as a public mutation path. That is sensible
only if late plugin contributions are a real product requirement.

The built-in AWS and GCP targets do not need this machinery for their own code.
They start from fixed synth class tuples. The dynamic path is there so
`PluginRegistry.add_synth(...)` can inject new synth instances into a live
target object after it already exists.

I found explicit coverage for that late-registration path in
`tests/plugins/test_late_synth_registration.py`. I did not find comparable
evidence that the built-in targets need the same level of runtime mutability.

Recommendation:

- decide explicitly whether late plugin synth registration is a supported
  product feature
- if not, delete `register_synth(...)` and build targets from static dispatch
  tables only
- if yes, keep plugin mutation as a small overlay instead of making the built-in
  targets themselves mutable registries

### 5. The protocol is still weakly typed where it matters most

Examples:

- `SynthFn = Callable[[SynthContext[Any]], SynthResult]`
- `SynthResult.primary: Any`
- `SynthResult.extras: tuple[Any, ...]`
- `SynthResult.env_vars: Mapping[str, Any]`
- `SynthResult.outputs: Mapping[str, Any]`
- `SynthSpec.tokens: tuple[type[Any], ...]`
- `SynthContext.state: dict[str, object]`

This means the current protocol does not really provide end-to-end static safety
for Pulumi resource graphs. It mostly guarantees only the outer function shape.

That is not automatically wrong. Pulumi resource objects are provider-specific,
and some `Any` is unavoidable. The problem is that the code is paying the full
cost of a generic protocol and pydantic-driven metadata model while still
needing `cast(...)`, `Any`, and late normalization at the important seams.

Recommendation:

- keep only the typed pieces that materially improve correctness
  - typed target config
  - typed bound resource and environment inputs
  - typed backend token declarations
- reduce or isolate the provider-object payload parts that cannot be strongly
  typed anyway

### 6. `skaal where` metadata is coupled tightly to deploy importability

`skaal.api._where` now contains built-in fallback tables and a
`_get_deploy_target_safely(...)` helper because deploy target import may fail
when optional provider SDKs are absent.

That fallback is useful for users, but architecturally it shows the wrong thing
owns the metadata. Read-only location lookup should not need to tiptoe around
deploy target initialization.

The current design also duplicates `where` metadata ownership:

- synth modules carry `WhereSpec`
- `BaseDeployTarget` merges it
- `skaal.api._where` can also maintain out-of-band fallback data

Recommendation:

- make `where` metadata load from a surface that is independent from synth
  registration
- let deploy synth registration consume that metadata if needed, not own it

### 7. AWS and GCP target packages repeat the same lazy wrapper shape

Both built-in target packages define a lazy target wrapper whose main job is:

- ensure built-in synth classes are registered once
- forward `lookup_synth(...)`
- forward `supported_backends()`
- forward `where_*` metadata accessors

That suggests the lazy wrapper is not provider-specific architecture. It is a
shared workaround for the current registration strategy.

Recommendation:

- replace the repeated AWS/GCP wrapper pattern with one shared helper if the
  lazy path stays
- or, preferably, remove the lazy wrapper layer for built-ins and register
  explicit fixed targets directly

## Recommended Target State

### Keep

- `SynthContext` as the deploy-side per-resource input object
- `SynthModule` subclasses as the unit of provider-specific synthesis logic
- the topological `synthesize_stack(...)` walker and fallback storage-first /
  compute-second ordering
- typed per-target config models (`AwsEnvConfig`, `GcpEnvConfig`, etc.)

### Delete or Move

- delete legacy `SynthSpec(backends=...)` and legacy `kinds` input
- move `WhereSpec` ownership out of `DeployTarget`
- stop routing built-in targets through silent global re-registration
- stop using mutable target instances as the built-in registration mechanism
- delete repeated AWS/GCP lazy-target wrapper code if built-ins stay static

### Strong decision required

This subsystem needs one explicit product decision:

1. plugin-contributed deploy targets and late synth registration are core product
   features
2. built-in AWS/GCP deploy is the product, and plugin mutation is optional or
   removable

The current code is carrying the complexity of option 1 even on the built-in
path.

## Change Plan

### Phase 1: Delete the legacy protocol branches

1. Make `SynthSpec.tokens` mandatory.
2. Delete `backends` input normalization and `kinds` compatibility handling.
3. Update `tests/deploy/test_protocol.py` to the token-only surface.

This is the cheapest reduction and should happen first.

### Phase 2: Split `where` metadata from deploy targets

1. Move provider console resolvers and resource-type preferences out of
   `DeployTarget`.
2. Make `skaal.api._where` load that metadata directly, without deploy-target
   lookup.
3. Remove `where_console_url_resolvers()` and
   `where_resource_type_preferences()` from the deploy protocol.

This clarifies ownership and removes the current fallback complexity.

### Phase 3: Simplify the built-in target path

1. Replace silent global overwrite registration for built-ins with explicit
   built-in target objects.
2. Remove the lazy built-in synth registration wrappers, or collapse them into
   one shared helper if they must remain.
3. Make `program.py` resolve the target once per program execution instead of
   re-looking it up in multiple layers.

### Phase 4: Decide the plugin story and shrink around it

Choose one of the following.

#### Option A: Keep plugin target extension

1. Keep a plugin overlay registry, not mutable built-in target objects.
2. Make collisions explicit instead of silent overwrite.
3. Keep late synth registration only for plugin-contributed targets or explicit
   extension points.

#### Option B: Delete plugin target mutation

1. Remove `register_synth(...)` from `DeployTarget`.
2. Make `BaseDeployTarget` or its replacement immutable after construction.
3. Delete late-synth plugin test coverage and the associated mutation hooks.

Under the current code shape and the user's no-backcompat constraint, Option B
is the smaller codebase.

## Bottom Line

The deploy subsystem is carrying dynamic-extension complexity at every layer:
protocol metadata, mutable target objects, global singleton registration, lazy
imports, and `where` fallbacks. Most of that cost is not required to synthesize
the built-in AWS and GCP stacks.

If the goal is a smaller codebase, the shortest path is:

1. delete the legacy `SynthSpec` compatibility shim
2. split `where` metadata from deploy target ownership
3. make built-in targets explicit and mostly static
4. either isolate plugin mutation as a small overlay or delete it entirely
