"""Non-regression: deploy `todo_api` against GCP, exercise the API, destroy.

Uses Cloud Run + Firestore (the default GCP slots in the binding defaults
table). The GCP project is selected from the `SKAAL_NONREGRESSION_GCP_PROJECT`
environment variable so this test does not bake a project id into the repo.

Phase 9 Stage 3 (ADR 043 §4) deleted the `[env.<name>]` TOML overlay that the
non-regression suite originally used to flip the example's deploy target. The
example now declares its envs inline via `app.env(...)`, which always pins
`prod` to AWS. To keep this test exercising the GCP path without modifying
the shared example, the conftest writes a small wrapper module that imports
the example's `app` and overwrites `app.envs["prod"]` with a GCP environment.
The deploy spec then points at `wrapper:app`.
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import httpx
import pytest

from tests.nonregression.conftest import (
    deployed_stack,
    find_endpoint_url,
)

GCP_PROJECT_ENV = "SKAAL_NONREGRESSION_GCP_PROJECT"
GCP_REGION_ENV = "SKAAL_NONREGRESSION_GCP_REGION"


def _skaal_toml(project: str, region: str) -> str:
    # Phase 9 Stage 3 deleted the TOML env loader. The file is written by the
    # conftest for backwards-compat plumbing but is no longer consulted by the
    # deploy path; the real env switch happens via `_gcp_env_wrapper` below.
    return textwrap.dedent(
        f"""
        # Dead file post-ADR 043 §4 — see module docstring.
        [env.prod]
        target = "gcp"
        region = "{region}"
        project = "{project}"
        """
    ).lstrip()


def _gcp_env_wrapper(project: str, region: str) -> str:
    return textwrap.dedent(
        f'''
        """Test-only wrapper that re-targets the example's `prod` env at GCP."""

        from app.app import app
        from skaal.binding import Environment
        from skaal.resources import Target

        app.envs["prod"] = Environment(
            name="prod",
            target=Target.GCP,
            project={project!r},
            region={region!r},
        )
        '''
    ).lstrip()


def test_todo_api_gcp_deploy(tmp_path: Path) -> None:
    """Provision `examples/todo_api` against GCP Cloud Run, then tear down."""
    pytest.importorskip("pulumi", reason="`pulumi` automation API required.")
    pytest.importorskip("pulumi_gcp", reason="`pulumi_gcp` required for GCP resources.")

    project = os.environ.get(GCP_PROJECT_ENV)
    if not project:
        pytest.skip(
            f"{GCP_PROJECT_ENV} unset — set it to the GCP project that should "
            "host the throwaway non-regression stack."
        )
    region = os.environ.get(GCP_REGION_ENV, "us-central1")

    with deployed_stack(
        tmp_path,
        example="todo_api",
        skaal_toml=_skaal_toml(project, region),
        env_name="prod",
        app_spec="wrapper:app",
        target="gcp",
        deploy_budget_seconds=600,
        gcp_project=project,
        # Ship the wrapper as a package (`wrapper/__init__.py`) — a top-level
        # `wrapper.py` module would resolve `_resolve_user_package_dir` to the
        # project root, and `_copy_user_package` would then recurse into the
        # in-progress `.skaal/build/...` directory.
        extra_files={"wrapper/__init__.py": _gcp_env_wrapper(project, region)},
    ) as stack:
        base_url = find_endpoint_url(stack.deploy_stdout, marker="run.app")

        with httpx.Client(base_url=base_url, timeout=30.0) as client:
            created = client.post(
                "/todos",
                json={
                    "id": "nonregression-gcp",
                    "title": "nonregression",
                    "description": "from CI",
                },
            )
            assert created.status_code == 201, created.text

            listed = client.get("/todos")
            assert listed.status_code == 200, listed.text
            ids = [t["id"] for t in listed.json().get("todos", [])]
            assert "nonregression-gcp" in ids, (
                f"nonregression-gcp missing from /todos response: {listed.json()}"
            )
