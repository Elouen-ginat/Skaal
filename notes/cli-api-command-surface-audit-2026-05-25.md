# CLI/API Command Surface Audit

Date: 2026-05-25

## Scope

This pass inspected the command-loading and Python-API boundary that sits
between the user-facing CLI, the programmatic `skaal.api` surface, and the
deploy/runtime orchestration helpers.

Files inspected directly:

- `skaal/cli/_load.py`
- `skaal/cli/build_cmd.py`
- `skaal/cli/deploy_cmd.py`
- `skaal/cli/destroy_cmd.py`
- `skaal/cli/doctor_cmd.py`
- `skaal/cli/run_cmd.py`
- `skaal/cli/plan_cmd.py`
- `skaal/cli/map_cmd.py`
- `skaal/cli/trace_cmd.py`
- `skaal/cli/where_cmd.py`
- `skaal/api/__init__.py`
- `skaal/api/_commands.py`
- `skaal/api/_plan.py`
- `skaal/deploy/__init__.py`
- `skaal/stubs/emit.py`
- `tests/test_api.py`
- `tests/cli/test_load_types.py`
- `tests/cli/test_plan_cmd.py`
- `docs/reference/python-api-cli-parity.md`
- `docs/concepts.md`
- `.github/workflows/infra-diff.yml`

## Executive Summary

- `skaal.cli._load` is no longer a CLI-private helper module. It is already a
  shared kernel used by `skaal.api`, `skaal.deploy`, tests, and CI workflow
  automation.
- The command surface is split inconsistently between CLI verbs and
  `skaal.api`: some commands duplicate orchestration almost line-for-line,
  others reuse only data types, and others bypass the public Python API
  entirely.
- The `skaal.api` command wrappers (`build`, `deploy`, `destroy`, `doctor`,
  `run`, `stubs`) appear to be consumed only by `tests/test_api.py`; I found no
  production-code or workflow consumers.
- The code currently claims a CLI-parity Python API, but several command
  behaviors have already drifted.
- The `App` loading seam is weakly typed and weakly validated: `load_app()`
  returns `Any`, API wrappers repeat `isinstance(App)` guards, and the CLI does
  not centralize that validation at the import boundary.

## Findings

### 1. `skaal.cli._load` is misnamed: it is a shared core boundary now

`skaal.cli._load` currently defines:

- `AppSpec`
- `LoadedPlan`
- `resolve_app_target`
- `resolve_app_spec`
- `load_app`
- `load_plan`
- `load_bound_plan`

That would be fine if the module were genuinely CLI-only. It is not.

Direct consumers found during inspection:

- `skaal/api/__init__.py`
- `skaal/api/_commands.py`
- `skaal/deploy/__init__.py`
- `skaal/deploy/build.py`
- `tests/test_api.py`
- `tests/cli/test_load_types.py`
- `.github/workflows/infra-diff.yml`

The strongest ownership smell is `AppSpec`:

- it is defined under `skaal.cli._load`
- `skaal.deploy` re-exports it as a deploy-facing public type
- deploy tests import it from `skaal.deploy`

That means a CLI-internal module is the actual source of truth for a type the
deploy layer depends on.

Recommendation:

- move `AppSpec`, `LoadedPlan`, and the app/plan resolution helpers into a
  non-CLI module owned by the command/deploy boundary
- make the CLI import that shared module, not the other way around

The exact module name is secondary. The important change is ownership.

### 2. Critical commands duplicate the same orchestration in two public surfaces

The following pairs duplicate nearly the same control flow:

- `skaal/cli/build_cmd.py::build` and `skaal/api/_commands.py::build`
- `skaal/cli/deploy_cmd.py::deploy` and `skaal/api/_commands.py::deploy`
- `skaal/cli/destroy_cmd.py::destroy` and `skaal/api/_commands.py::destroy`
- `skaal/cli/run_cmd.py::run` and `skaal/api/_commands.py::run`

The duplicated steps are the core product flow, not just rendering:

- parse app target
- load app
- resolve env / lock / out dir
- bind plan
- render artefacts
- optionally invoke Pulumi
- optionally update `skaal.lock`

This is not just code repetition. It creates two places where behavior can
drift.

The drift has already started:

- `skaal.api.build()` has no `dev` parameter even though the CLI `build`
  command exposes `--dev` and the underlying `build_artefacts(...)` path
  supports it
- `skaal.api.deploy()` and `skaal.api.destroy()` also do not expose the CLI's
  `--dev` mode
- `skaal.api.run()` hardcodes `127.0.0.1:8000`; the CLI `run` command resolves
  host/port through `skaal.settings`
- `skaal.api.doctor()` returns one `DoctorReport`; the CLI `doctor` command
  prints the toolchain table, Docker daemon state, and all environments when
  `--env` is omitted

These are already different products wearing the same name.

Recommendation:

- pick one canonical implementation layer for command behavior
- make the other surface a thin adapter over it

If Python command parity is a real product goal, the canonical layer should be
the programmatic one and the CLI should become argument parsing + rendering.
If it is not a real product goal, the command-like `skaal.api` wrappers should
be deleted instead of maintained as a second public surface.

### 3. The command surface is inconsistent even inside the CLI

Some CLI commands already lean on `skaal.api` utilities:

- `skaal/cli/plan_cmd.py` imports `PlanDiff`, `diff_plan`, and
  `render_plan_diff_markdown`
- `skaal/cli/where_cmd.py` calls `skaal.api.locate`

Other CLI commands bypass the higher-level Python API even when a matching API
operation exists:

- `skaal/cli/map_cmd.py` does not call `skaal.api.resources`
- `skaal/cli/trace_cmd.py` does not call `skaal.api.find_source`
- `skaal/cli/plan_cmd.py` does not call `skaal.api.plan`

So the current architecture is neither:

- CLI built on a canonical Python operations layer

nor:

- CLI and Python API built independently for clearly different goals

It is a half-shared surface, which is the hardest shape to keep minimal.

### 4. `skaal.api` is split across two modules with overlapping private helpers

`skaal.api` currently has two implementation centers:

- `skaal/api/__init__.py`
  - `plan`
  - `resources`
  - `find_source`
  - `locate`
  - `_resolve_app_ref`
  - lazy export routing through `__getattr__`
- `skaal/api/_commands.py`
  - `build`
  - `deploy`
  - `destroy`
  - `doctor`
  - `run`
  - `stubs`
  - `_resolve_build_target`
  - `_resolve_app_target`

This creates a second duplication seam inside the API package itself:

- `_resolve_app_ref` in `api.__init__`
- `_resolve_app_target` in `api._commands`
- `_resolve_build_target` in `api._commands`

All three exist because `load_app()` returns `Any` and the type narrowing is
not centralized.

Recommendation:

- move all real implementations into one internal operations module
- keep `skaal.api.__init__` as explicit re-export glue only
- delete the overlapping target-resolution helpers once the load boundary is
  typed correctly

### 5. `load_app()` is typed too weakly and validated too late

`skaal/cli/_load.py::load_app()` currently returns `Any`.

Consequences:

- API helpers have to re-check `isinstance(resolved, App)` in multiple places
- CLI commands treat the result as an `App` without a shared runtime check
- static typing cannot prove much at the command boundary

The intended behavior is already clear from the call sites: the command surface
does not want an arbitrary attribute. It wants a Skaal `App`.

Recommendation:

- split the current behavior into two layers
  - a raw symbol importer, if needed
  - a validated `load_app()` / `resolve_app()` that returns `App`
- make the validation happen exactly once at the boundary

That would delete:

- repeated `isinstance(..., App)` guards in `skaal.api`
- some `Any`-driven type widening
- a class of late failures in CLI command execution

I did not find tests asserting that the CLI rejects a `module:attribute`
reference that resolves to a non-`App` object. That validation gap should be
made explicit if this seam stays.

### 6. There are dead and near-dead helpers in the loading layer

`load_app_spec()` in `skaal/cli/_load.py` appears unused. Search hits only
found its definition.

That makes it a straightforward deletion candidate.

`load_bound_plan()` is only a one-line convenience wrapper over
`load_plan(...).bound`, but it is still used by the run paths (`cli.run` and
`api.run`). It is not dead, but it should be evaluated only after the larger
command-boundary decision is made.

### 7. Public and private surfaces have drifted out of sync

Two concrete examples show the boundary is already unclear to both humans and
automation.

#### Stale user-facing docs

`docs/concepts.md` still tells users to write:

```python
from skaal.api import load_plan
```

But `load_plan` is not part of the public `skaal.api` surface.

#### Workflow automation reaches into CLI internals

`.github/workflows/infra-diff.yml` snapshots bound plans by importing:

```python
from skaal.cli._load import load_app, load_plan
```

That is a strong sign the repo lacks a clearly supported non-CLI operations
module for automation.

### 8. The command-like `skaal.api` wrappers may be removable entirely

Search results found `api.build`, `api.deploy`, `api.destroy`, `api.doctor`,
`api.run`, and `api.stubs` only in `tests/test_api.py`.

I found no production-code, workflow, or docs examples importing those names
directly as real application usage.

By contrast, the lower-level API pieces do have real reuse:

- `PlanDiff` and diff helpers are used by the CLI and workflow automation
- `ResourceMap` is used by the CLI
- `locate` is used by `skaal where`

This suggests the repo may already be telling us what the minimal supported
Python API should be:

- keep the data/diff/where/trace helpers
- decide explicitly whether command-parity wrappers are worth keeping

Under the user's no-backcompat assumption, deleting the command-parity wrapper
set is a legitimate simplification option.

## Recommended Target State

### Keep

- one shared non-CLI module for app/plan resolution and value types
- plan/diff/resource-map/trace/location helpers that are already reused
- a single canonical implementation for build/deploy/destroy/run behavior

### Delete or Move

- move `AppSpec` and `LoadedPlan` out of `skaal.cli._load`
- delete `load_app_spec()`
- delete overlapping private target-resolution helpers once the load boundary is
  centralized
- either delete `skaal.api` command wrappers entirely, or make them the sole
  implementation and collapse the CLI onto them

### Strong decision required

This subsystem needs a product decision before cleanup starts:

1. `skaal.api` is a real CLI-parity surface
2. `skaal.api` is a smaller programmatic helper surface, not a command-parity layer

The current code tries to do both and gets the worst of both options.

## Change Plan

### Phase 1: Establish one owned operations module

1. Move `AppSpec`, `LoadedPlan`, and app/plan resolution helpers out of
   `skaal.cli._load` into a shared internal module.
2. Update `skaal.deploy`, `skaal.api`, the CLI, tests, and workflow automation
   to import from that owned module.
3. Delete `load_app_spec()`.

This is the boundary fix everything else depends on.

### Phase 2: Centralize `App` resolution and typing

1. Make the validated app-loader return `App`, not `Any`.
2. Add one shared error path for non-`App` targets.
3. Delete duplicated `_resolve_app_ref` / `_resolve_app_target` /
   `_resolve_build_target` logic.

### Phase 3: Make the command surface coherent

Choose one of the following.

#### Option A: Keep CLI-parity Python commands

1. Move command implementations into one programmatic operations module.
2. Make CLI verbs thin adapters that parse args, call operations, and render.
3. Restore actual parity:
   - add missing `dev` parameters where the CLI already has them
   - make `api.run()` respect settings-based host/port defaults or state clearly
     that it does not
   - decide whether `api.doctor()` should mirror the CLI's multi-environment and
     Docker-daemon reporting

#### Option B: Delete command-parity Python commands

1. Remove `build`, `deploy`, `destroy`, `doctor`, `run`, and `stubs` from
   `skaal.api`.
2. Keep only the lower-level reusable inspection/data helpers.
3. Delete `tests/test_api.py` coverage that exists only for the parity wrappers.
4. Rewrite the API docs to stop advertising the larger command-like surface.

Under the current evidence, Option B is the smaller codebase.

### Phase 4: Repair docs and automation references

1. Stop documenting `from skaal.api import load_plan` unless it becomes public.
2. Stop teaching workflows to import `skaal.cli._load` directly.
3. Rewrite the `python-api-cli-parity` page to match the chosen product shape.

## Bottom Line

The command-loading layer has quietly become one of the repo's messier
ownership boundaries. A CLI-private module now hosts shared core types,
command orchestration lives in two public surfaces, and the advertised
CLI-parity Python API is only partially real.

If the goal is a smaller codebase, the shortest path is:

1. move the shared load/value types out of `skaal.cli`
2. centralize validated `App` loading
3. choose whether command-parity Python wrappers should exist at all
4. delete the surface that loses that decision
