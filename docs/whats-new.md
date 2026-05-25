# What's new

This page tracks the current `0.4.0a0` documentation surface: what is here now, what is intentionally deferred, and how to think about the current alpha.

## In the current alpha

- Code-first primitives: `App`, `Module`, `Store`, `Table`, `BlobStore`, and `Topic`
- Named environments from `skaal.toml`
- Plan binding and lock pinning through `skaal.lock`
- Local runtime, mounted ASGI apps, and deploy rendering
- CLI commands for `run`, `plan`, `map`, `build`, `deploy`, `where`, `trace`, `stubs`, and `doctor`

## Deferred or still landing

- `skaal init` project scaffolding
- the public migration command group
- more CLI polish around environment and stack workflows
- broader GCP coverage and follow-up target work

## Maintainer smoke results

- 2026-05-25: ADR 035 Decision 3 / ADR 042 BigQuery smoke passed against project `skaal-test` with ADC-backed credentials. `uv run pytest tests/smoke/test_bigquery_sales.py -q` passed after exporting `SKAAL_RUN_BIGQUERY_SMOKE=1`, `GOOGLE_APPLICATION_CREDENTIALS=%APPDATA%\gcloud\application_default_credentials.json`, and `GOOGLE_CLOUD_PROJECT=skaal-test`. The maintainer smoke now proves the shipped `examples.bigquery_sales` surface resolves `Sale.native()` to a real `google.cloud.bigquery.Client` under local runtime wiring.
- 2026-05-25: ADR 035 Decision 4 AWS smoke now reaches a successful `skaal deploy --env prod --yes --dev` with current-checkout imports, exported AWS CLI session credentials, and Docker-backed image builds, but the observed wall-clock was 335.0 seconds, over the ADR 028 §12 criterion 9 budget of 300 seconds. `tests/smoke/test_todo_api_aws.py` now decodes subprocess output with replacement and always tears the stack down after a successful deploy, even when the timing assertion fails. 7.8 stays open until the deploy path is profiled below five minutes or the criterion is explicitly amended.

## If you need the previous line

There is no migration path from `0.3.x` to the current line. If you need that release, pin `skaal==0.3.1`.

## How to read this docs set

- Start with [Get started](getting-started.md) for the local loop.
- Read [Concepts](concepts.md) and [How it works](how-it-works.md) for the model.
- Use [Examples](examples.md) and [CLI commands](cli.md) once you want complete flows.
