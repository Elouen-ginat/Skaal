"""ADR 043 Phase 13 — deploy perf budget for `examples/todo_api` on AWS.

This is an opt-in maintainer-run test. It provisions a real AWS stack,
times `skaal deploy`, performs a minimal API round-trip, then tears the
stack down again. Default `pytest tests/` runs collect the file but skip
it unless `SKAAL_PERF=1` is set.

The deploy invocation mirrors the §7.8 smoke harness so both perf and
smoke exercise the same code path. The only differences are:

- this test enforces the tighter ADR 043 Phase 13 240-second budget
  (vs. the 300-second ADR 028 §12 criterion 9 budget);
- this test runs under the `SKAAL_PERF` gate (smoke is `SKAAL_RUN_AWS_SMOKE`),
  so a maintainer can opt into perf alone without rerunning the wider
  smoke when chasing the Phase 13 budget.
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

PERF_GATE = "SKAAL_PERF"
DEPLOY_BUDGET_SECONDS = 240
SMOKE_ENV = "prod"


def _requires_perf_gate() -> None:
    if os.environ.get(PERF_GATE) != "1":
        pytest.skip(
            f"Deploy perf disabled — set {PERF_GATE}=1 to opt in. "
            "Maintainer-run only; CI does not opt in."
        )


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
    env = {}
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


def test_todo_api_aws_deploy_stays_within_phase_13_budget(tmp_path: Path) -> None:
    """Deploy `examples/todo_api` to AWS in under the ADR 043 Phase 13 budget."""
    _requires_perf_gate()
    pytest.importorskip(
        "pulumi",
        reason="`pulumi` SDK required for stack teardown via automation API.",
    )
    pytest.importorskip(
        "pulumi_aws",
        reason="`pulumi_aws` required to instantiate AWS resources.",
    )

    repo_root = Path(__file__).resolve().parents[2]
    project_dir = tmp_path / "todo_api_perf"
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
            f"{DEPLOY_BUDGET_SECONDS}s Phase 13 budget (ADR 043 §7 / §9)."
        )

        base_url = _api_gateway_url(deploy.stdout)

        with httpx.Client(base_url=base_url, timeout=30.0) as client:
            created = client.post(
                "/todos",
                json={"id": "perf-1", "title": "perf test", "description": "deploy budget"},
            )
            assert created.status_code == 201, created.text

            listed = client.get("/todos")
            assert listed.status_code == 200, listed.text
            payload = listed.json()
            ids = [todo["id"] for todo in payload.get("todos", [])]
            assert "perf-1" in ids, f"perf-1 missing from /todos response: {payload}"
    finally:
        stack.destroy(on_output=lambda _msg: None)
