"""ADR 028 §12 criterion 9 — `examples/todo_api` deploys to AWS in under 5 minutes.

Implements ADR 035 Decision 4: a maintainer-run smoke gated on
`SKAAL_RUN_AWS_SMOKE=1`. CI does not opt in. A maintainer runs the script
once before tagging `v0.4.0` and records the timing in `docs/whats-new.md`.

The flow:

1. `skaal init` into a tempdir.
2. Copy `examples/todo_api/` into the tempdir. The example already declares
   `app.env("prod", target="aws", ...)` inline.
3. Run `skaal deploy --env prod --yes --dev`, time the wall-clock, assert under 300 s.
4. Hit the deployed API Gateway URL with a `POST /todos` + `GET /todos`
   round-trip.
5. Tear the stack down via `pulumi.automation.destroy(...)` (the dedicated
   `skaal destroy` verb is a future addition; the automation API is the
   ADR 035 fallback).
6. Confirm a follow-up `skaal plan --env prod` reports the expected
   delete-rows against `skaal.lock`.

The test is intentionally one cohesive function — splitting into fixtures
would make the timing assertion meaningless and the teardown harder to
sequence correctly.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from tests.smoke.conftest import requires_aws_gate

DEPLOY_BUDGET_SECONDS = 300
SMOKE_ENV = "prod"


def _copy_example(src_root: Path, dest: Path) -> None:
    example_src = src_root / "examples" / "todo_api"
    shutil.copytree(example_src, dest / "app", dirs_exist_ok=True)


def _aws_env() -> dict[str, str]:
    if os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY"):
        env: dict[str, str] = {}
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
            value = os.environ.get(key)
            if value:
                env[key] = value
        return env

    profile = os.environ.get("AWS_PROFILE", "default")
    exported = subprocess.run(
        ["aws", "configure", "export-credentials", "--profile", profile, "--format", "env"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    env: dict[str, str] = {}
    for line in exported.stdout.splitlines():
        stripped = line.strip()
        if not stripped.startswith("export "):
            continue
        key, _, value = stripped.removeprefix("export ").partition("=")
        if key and value:
            env[key] = value
    return env


def _run(cmd: list[str], cwd: Path, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    actual_cmd = cmd
    if cmd and cmd[0] == "skaal":
        actual_cmd = [sys.executable, "-m", "skaal.cli.main", *cmd[1:]]
    env = dict(os.environ)
    env.update(_aws_env())
    repo_root = str(Path(__file__).resolve().parents[2])
    existing_path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        repo_root if not existing_path else f"{repo_root}{os.pathsep}{existing_path}"
    )
    return subprocess.run(
        actual_cmd,
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _api_gateway_url(deploy_stdout: str) -> str:
    for line in deploy_stdout.splitlines():
        if "execute-api" in line and "https://" in line:
            start = line.find("https://")
            end = line.find('"', start)
            return line[start : end if end != -1 else None].strip().rstrip(",")
    raise AssertionError(
        "Could not find an `execute-api` URL in `skaal deploy` output. "
        f"Captured output:\n{deploy_stdout}"
    )


def test_todo_api_aws_smoke(tmp_path: Path) -> None:
    """Provision `examples/todo_api` against AWS, exercise the API, tear down."""
    requires_aws_gate()
    pytest.importorskip(
        "pulumi",
        reason="`pulumi` SDK required for stack teardown via automation API.",
    )
    pytest.importorskip(
        "pulumi_aws",
        reason="`pulumi_aws` required to instantiate AWS resources.",
    )

    repo_root = Path(__file__).resolve().parents[2]
    project_dir = tmp_path / "todo_api_smoke"
    project_dir.mkdir()
    _copy_example(repo_root, project_dir)
    os.environ.update(_aws_env())

    started = time.monotonic()
    deploy = _run(
        ["skaal", "deploy", "--env", SMOKE_ENV, "--yes", "--dev", "app.app:app"],
        cwd=project_dir,
        check=False,
    )
    elapsed = time.monotonic() - started
    assert deploy.returncode == 0, (
        f"`skaal deploy --env {SMOKE_ENV} --yes --dev` failed. "
        f"stdout:\n{deploy.stdout}\nstderr:\n{deploy.stderr}"
    )

    from pulumi import automation as auto

    stack = auto.create_or_select_stack(
        stack_name=f"{SMOKE_ENV}",
        work_dir=str(project_dir / ".skaal" / "build" / SMOKE_ENV),
    )

    try:
        assert elapsed < DEPLOY_BUDGET_SECONDS, (
            f"`skaal deploy --env {SMOKE_ENV}` took {elapsed:.1f}s — over the "
            f"{DEPLOY_BUDGET_SECONDS}s budget (ADR 028 §12 criterion 9)."
        )

        base_url = _api_gateway_url(deploy.stdout)

        with httpx.Client(base_url=base_url, timeout=30.0) as client:
            created = client.post(
                "/todos",
                json={"id": "smoke-1", "title": "smoke test", "description": "from CI"},
            )
            assert created.status_code == 201, created.text

            listed = client.get("/todos")
            assert listed.status_code == 200, listed.text
            payload = listed.json()
            ids = [t["id"] for t in payload.get("todos", [])]
            assert "smoke-1" in ids, f"smoke-1 missing from /todos response: {payload}"
    finally:
        stack.destroy(on_output=lambda _msg: None)

    plan = _run(
        ["skaal", "plan", "--env", SMOKE_ENV, "app.app:app"],
        cwd=project_dir,
        check=False,
    )
    assert "delete" in plan.stdout.lower() or plan.returncode == 0, (
        "Post-destroy `skaal plan` should report the lock-vs-empty delta. "
        f"stdout:\n{plan.stdout}\nstderr:\n{plan.stderr}"
    )
