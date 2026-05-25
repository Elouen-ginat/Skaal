from __future__ import annotations

import os
from pathlib import Path

import pytest

from skaal.cli._pulumi import pulumi_backend_url_for_dir
from tests.nonregression.conftest import (
    DeployedStack,
    SessionStackSpec,
    _aws_lambda_log_groups_from_resources,
    _coerce_session_stack_spec,
    _project_pulumi_env,
    _stack_name,
    assert_aws_http_status,
)


def test_stack_name_matches_deploy_target_convention() -> None:
    assert _stack_name("kitchen_sink", "prod") == "kitchen_sink-prod"
    assert _stack_name("", "prod") == "prod"


def test_project_pulumi_env_sets_local_backend_and_restores(tmp_path: Path) -> None:
    previous_backend = os.environ.get("PULUMI_BACKEND_URL")
    previous_passphrase = os.environ.get("PULUMI_CONFIG_PASSPHRASE")
    previous_token = os.environ.get("PULUMI_ACCESS_TOKEN")

    try:
        os.environ.pop("PULUMI_BACKEND_URL", None)
        os.environ.pop("PULUMI_CONFIG_PASSPHRASE", None)
        os.environ.pop("PULUMI_ACCESS_TOKEN", None)

        expected = pulumi_backend_url_for_dir(tmp_path / ".skaal" / "pulumi-state")

        with _project_pulumi_env(tmp_path):
            assert os.environ["PULUMI_CONFIG_PASSPHRASE"] == ""
            assert os.environ["PULUMI_BACKEND_URL"] == expected

        assert os.environ.get("PULUMI_BACKEND_URL") is None
        assert os.environ.get("PULUMI_CONFIG_PASSPHRASE") is None
    finally:
        if previous_backend is None:
            os.environ.pop("PULUMI_BACKEND_URL", None)
        else:
            os.environ["PULUMI_BACKEND_URL"] = previous_backend

        if previous_passphrase is None:
            os.environ.pop("PULUMI_CONFIG_PASSPHRASE", None)
        else:
            os.environ["PULUMI_CONFIG_PASSPHRASE"] = previous_passphrase

        if previous_token is None:
            os.environ.pop("PULUMI_ACCESS_TOKEN", None)
        else:
            os.environ["PULUMI_ACCESS_TOKEN"] = previous_token


def test_extracts_lambda_log_groups_from_pulumi_resources() -> None:
    resources = [
        {
            "type": "aws:cloudwatch/logGroup:LogGroup",
            "outputs": {"name": "/aws/lambda/skaal-api"},
        },
        {
            "type": "aws:lambda/function:Function",
            "outputs": {"name": "skaal-api"},
        },
        {
            "type": "aws:cloudwatch/logGroup:LogGroup",
            "outputs": {"name": "/aws/lambda/skaal-worker"},
        },
    ]

    assert _aws_lambda_log_groups_from_resources(resources) == [
        "/aws/lambda/skaal-api",
        "/aws/lambda/skaal-worker",
    ]


def test_coerces_session_stack_spec_from_dict() -> None:
    spec = _coerce_session_stack_spec(
        {
            "example": "todo_api",
            "skaal_toml": '[env.prod]\ntarget = "aws"\nregion = "us-east-1"\n',
            "target": "aws",
            "env_name": "prod",
        }
    )

    assert spec == SessionStackSpec(
        example="todo_api",
        skaal_toml='[env.prod]\ntarget = "aws"\nregion = "us-east-1"\n',
        target="aws",
    )


def test_failed_aws_http_status_includes_debug_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    stack = DeployedStack(
        project_dir=Path("."),
        env_name="prod",
        target="aws",
        app_spec="app.app:app",
        app_name="kitchen_sink",
        deploy_stdout="",
        deploy_stderr="",
    )

    monkeypatch.setattr(
        "tests.nonregression.conftest._aws_lambda_debug_dump",
        lambda *args, **kwargs: "[log-group]\nboom",
    )

    with pytest.raises(AssertionError, match="Recent CloudWatch logs") as exc_info:
        assert_aws_http_status(
            status_code=500,
            expected_status=201,
            response_text="Internal Server Error",
            request_desc="POST https://example.execute-api.us-east-1.amazonaws.com/users",
            stack=stack,
            region="us-east-1",
        )

    assert "boom" in str(exc_info.value)
