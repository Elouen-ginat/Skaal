"""ADR 043 Phase 13 — deploy perf budget for `examples/todo_api` on AWS.

This is an opt-in maintainer-run test. It provisions a real AWS stack,
times `skaal deploy`, performs a minimal API round-trip, then tears the
stack down again. Default `pytest tests/` runs collect the file but skip
it unless `SKAAL_PERF=1` is set.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest

PERF_GATE = "SKAAL_PERF"
DEPLOY_BUDGET_SECONDS = 240
SMOKE_ENV = "prod"
SKAAL_TOML = """
[env.prod]
target = "aws"
region = "us-east-1"
""".lstrip()


def _requires_perf_gate() -> None:
    if os.environ.get(PERF_GATE) != "1":
        pytest.skip(
            f"Deploy perf disabled — set {PERF_GATE}=1 to opt in. "
            "Maintainer-run only; CI does not opt in."
        )


def _copy_example(src_root: Path, dest: Path) -> None:
    example_src = src_root / "examples" / "todo_api"
    shutil.copytree(example_src, dest / "app", dirs_exist_ok=True)
    (dest / "skaal.toml").write_text(SKAAL_TOML, encoding="utf-8")


def _run(cmd: list[str], cwd: Path, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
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

    started = time.monotonic()
    deploy = _run(
        ["skaal", "deploy", "--env", SMOKE_ENV, "app.app:app"],
        cwd=project_dir,
    )
    elapsed = time.monotonic() - started
    assert elapsed < DEPLOY_BUDGET_SECONDS, (
        f"`skaal deploy --env {SMOKE_ENV}` took {elapsed:.1f}s — over the "
        f"{DEPLOY_BUDGET_SECONDS}s Phase 13 budget (ADR 043 §7 / §9)."
    )

    base_url = _api_gateway_url(deploy.stdout)

    try:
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
        from pulumi import automation as auto

        stack = auto.create_or_select_stack(
            stack_name=f"{SMOKE_ENV}",
            work_dir=str(project_dir / ".skaal" / "build" / SMOKE_ENV),
        )
        stack.destroy(on_output=lambda _msg: None)
