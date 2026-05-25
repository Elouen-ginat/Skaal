from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import pytest

import tests.nonregression.conftest as nonregression_conftest
from tests.nonregression.conftest import DeployedStack, SessionStackSpec

_ORIGINAL_MANAGED_STACK = nonregression_conftest._managed_stack
_ORIGINAL_SESSION_REUSE_GATE = os.environ.get(nonregression_conftest.SESSION_REUSE_GATE)
_EVENTS: list[str] = []


@contextmanager
def _fake_managed_stack(project_dir: Path, example: str, skaal_toml: str, **kwargs: object):
    _EVENTS.append(f"enter:{example}:{project_dir.name}")
    yield DeployedStack(
        project_dir=project_dir,
        env_name=str(kwargs["env_name"]),
        target=str(kwargs["target"]),
        app_spec=str(kwargs["app_spec"]),
        app_name="session-app",
        deploy_stdout=f"deployed {example}",
        deploy_stderr="",
    )
    _EVENTS.append(f"exit:{example}:{project_dir.name}")


nonregression_conftest._managed_stack = _fake_managed_stack
os.environ[nonregression_conftest.SESSION_REUSE_GATE] = "1"

pytestmark = pytest.mark.parametrize(
    "session_stack",
    [
        SessionStackSpec(
            example="todo_api",
            skaal_toml='[env.prod]\ntarget = "aws"\nregion = "us-east-1"\n',
            target="aws",
        )
    ],
    indirect=True,
)


def teardown_module(module: object) -> None:
    nonregression_conftest._managed_stack = _ORIGINAL_MANAGED_STACK
    if _ORIGINAL_SESSION_REUSE_GATE is None:
        os.environ.pop(nonregression_conftest.SESSION_REUSE_GATE, None)
    else:
        os.environ[nonregression_conftest.SESSION_REUSE_GATE] = _ORIGINAL_SESSION_REUSE_GATE


def test_session_stack_yields_managed_handle(session_stack: DeployedStack) -> None:
    assert session_stack.app_name == "session-app"
    assert session_stack.target == "aws"
    assert session_stack.deploy_stdout == "deployed todo_api"


def test_session_stack_reuses_single_deploy(session_stack: DeployedStack) -> None:
    assert session_stack.project_dir.name == "project"
    assert _EVENTS == ["enter:todo_api:project"]
