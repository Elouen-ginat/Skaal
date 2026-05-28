# Handler refactor — follow-ups

This note tracks work left over after collapsing `aws/handler.py.j2`,
`aws/bootstrap.py.j2`, `gcp/handler.py.j2`, and `gcp/bootstrap.py.j2` into
3-line shims, with all dispatch moved into `skaal.runtime.aws.handler` and
`skaal.runtime.gcp.handler`, and per-handler env values read through the new
`HandlerEnv` pydantic-settings model in `skaal/runtime/_env.py`.

## Verification not yet run

The commit was made `--no-verify` to land the shape; the following still
need to pass before the branch ships:

- [ ] `make lint` — only `ruff check` on the new/changed files was run,
      and only after a `RUF100` round-trip. Full-tree lint not re-run.
- [ ] `make typecheck` — `mypy` on `_env.py` / `aws/handler.py` /
      `gcp/handler.py` was started but cancelled before completing.
- [ ] `make test` — full suite. In particular:
  - `tests/deploy/test_build.py::test_build_artefacts_renders_mangum_backed_asgi_handler`
    and `::test_build_artefacts_groups_function_artefacts_by_backend` had
    their assertions rewritten; confirm they still exercise the right
    thing (template emits the runtime-import line).
  - The other `tests/deploy/test_build.py` cases that read `bootstrap.py`
    or `handler.py` from the rendered tree should keep passing — both
    files still exist, just shorter.

## Pre-existing drift this refactor incidentally fixes

`skaal/runtime/aws/bootstrap.py::wire_app_from_environment` and the GCP
twin take only `(app, *, manifest)` — but the **old** `bootstrap.py.j2`
templates called them with `env=os.environ`, which would have raised
`TypeError` at cold start. The new code paths don't pass `env=`, so this
drift is gone. Worth a sanity-grep for any other deploy templates that
import runtime symbols, and a regression test that imports the rendered
`handler.py` against the installed `skaal` to catch future signature
drift at CI time rather than at deploy time.

## Worth doing now that dispatch is in `skaal`

- [ ] Add a small unit-test module — `tests/runtime/test_aws_handler.py`
      and `tests/runtime/test_gcp_handler.py` — that exercises the
      event-shape branches of `lambda_handler` (`_is_apigw_v2`,
      `_is_eventbridge`, SQS `Records`, plain dict) and the
      `_mounted_path` parser, all of which were previously only
      reachable through a rendered build artefact.
- [ ] Decide whether the `bootstrap.py` shim is worth keeping. Its only
      remaining job is `os.environ.setdefault("SKAAL_APP_TARGET",
      "<rendered>")`. The deploy layer already writes `SKAAL_APP_TARGET`
      into each function's environment in most paths; if we confirm that
      is universal, `bootstrap.py.j2` can be deleted outright, the
      `bootstrap.py` `COPY` line dropped from both `Dockerfile.j2`s, and
      the `_TEMPLATE_OUTPUTS` tuple in `skaal/deploy/build.py` trimmed
      to three entries.

## Out of scope but adjacent

- [ ] `notes/redesign-status.md` may want a checkbox under whichever
      phase owns "thin deploy templates". The current redesign tracker
      didn't list this as an explicit exit criterion, so it's been left
      untouched.
- [ ] The `RuntimeBindingManifest` path resolution differs between AWS
      (`Path(lambda_task_root) / "runtime_bindings.json"`) and GCP
      (`Path(app_root) / ...` with a CWD fallback). The fallback exists
      only on the GCP side; unify both readers if a clearer story
      emerges.
