"""Tests for the AWS deploy preflight (ADR 043 §6.3)."""

from __future__ import annotations

from typing import Any

import pytest

from skaal import App, Store
from skaal.errors import SkaalDeployError
from skaal.iam.identity import IdentityOverride
from skaal.preflight import aws as aws_preflight
from skaal.preflight.aws import (
    PreflightFinding,
    PreflightReport,
    preflight_aws_target,
)
from skaal.resources import Environment, LockFile, Target

CALLER_ARN = "arn:aws:iam::123456789012:user/deployer"


class _StubSTSClient:
    def __init__(
        self, *, arn: str | None = CALLER_ARN, raises: BaseException | None = None
    ) -> None:
        self._arn = arn
        self._raises = raises
        self.calls = 0

    def get_caller_identity(self) -> dict[str, Any]:
        self.calls += 1
        if self._raises is not None:
            raise self._raises
        if self._arn is None:
            return {}
        return {"Arn": self._arn, "Account": "123456789012", "UserId": "AIDA"}


class _StubIAMClient:
    """In-memory `iam:SimulatePrincipalPolicy` + `iam:GetRole` stand-in.

    `decisions` keys are the actions to deny; everything else is allowed.
    `simulate_raises` short-circuits the simulate call with the given
    error. `service_linked_role_present` flips the `get_role` behaviour.
    """

    def __init__(
        self,
        *,
        denied: set[str] | None = None,
        simulate_raises: BaseException | None = None,
        service_linked_role_present: bool = True,
    ) -> None:
        self._denied = denied or set()
        self._simulate_raises = simulate_raises
        self._slr_present = service_linked_role_present
        self.simulate_calls: list[dict[str, Any]] = []
        self.get_role_calls: list[str] = []

    def simulate_principal_policy(
        self,
        *,
        PolicySourceArn: str,
        ActionNames: list[str],
        ResourceArns: list[str],
    ) -> dict[str, Any]:
        self.simulate_calls.append(
            {
                "PolicySourceArn": PolicySourceArn,
                "ActionNames": tuple(ActionNames),
                "ResourceArns": tuple(ResourceArns),
            }
        )
        if self._simulate_raises is not None:
            raise self._simulate_raises
        return {
            "EvaluationResults": [
                {
                    "EvalActionName": name,
                    "EvalDecision": "implicitDeny" if name in self._denied else "allowed",
                }
                for name in ActionNames
            ]
        }

    def get_role(self, *, RoleName: str) -> dict[str, Any]:
        self.get_role_calls.append(RoleName)
        if not self._slr_present and RoleName == "AWSServiceRoleForRDS":
            raise RuntimeError("NoSuchEntity: role not found")
        return {"Role": {"RoleName": RoleName}}


def _aws_env(*, identities: dict[str, IdentityOverride] | None = None) -> Environment:
    return Environment(
        project="test",
        name="prod",
        target=Target.AWS,
        region="us-east-1",
        identities=identities or {},
    )


def _plan(
    env: Environment,
    *,
    with_postgres: bool = False,
    identity_slug: str | None = None,
) -> Any:
    app = App("deploy-fixture")

    @app.storage
    class Sessions(Store[int]):
        pass

    if with_postgres:
        from sqlmodel import Field

        from skaal import Table
        from skaal.backends.tokens import Postgres

        @app.storage(kind="relational")
        class Users(Table[Postgres], table=True):
            id: int | None = Field(default=None, primary_key=True)
            email: str = ""

    decorator = app.expose(identity=identity_slug) if identity_slug else app.expose()

    @decorator
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    return app.plan(env, lock=LockFile())


def _install_stubs(
    monkeypatch: pytest.MonkeyPatch,
    *,
    sts: _StubSTSClient | None = None,
    iam: _StubIAMClient | None = None,
) -> tuple[_StubSTSClient, _StubIAMClient]:
    sts_stub = sts or _StubSTSClient()
    iam_stub = iam or _StubIAMClient()
    monkeypatch.setattr(
        aws_preflight,
        "_aws_clients",
        lambda region: (sts_stub, iam_stub),
    )
    return sts_stub, iam_stub


def test_preflight_clean_when_all_actions_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _aws_env()
    bound = _plan(env)
    sts, iam = _install_stubs(monkeypatch)

    report = preflight_aws_target(bound, env)

    assert isinstance(report, PreflightReport)
    assert report.findings == ()
    assert sts.calls == 1
    # The CreateRole simulate fires once per *batch* of new identities (not
    # per identity) — assert the action shows up at least once.
    actions = {tuple(call["ActionNames"]) for call in iam.simulate_calls}
    assert ("iam:CreateRole",) in actions


def test_preflight_raises_when_sts_unauthorised(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _aws_env()
    bound = _plan(env)
    _install_stubs(
        monkeypatch,
        sts=_StubSTSClient(raises=RuntimeError("ExpiredToken")),
    )

    with pytest.raises(SkaalDeployError, match="sts:GetCallerIdentity"):
        preflight_aws_target(bound, env)


def test_preflight_raises_when_create_role_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _aws_env()
    bound = _plan(env)
    _install_stubs(monkeypatch, iam=_StubIAMClient(denied={"iam:CreateRole"}))

    with pytest.raises(SkaalDeployError, match=r"iam:CreateRole"):
        preflight_aws_target(bound, env)


def test_preflight_simulates_put_role_policy_against_existing_arn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pinned_arn = "arn:aws:iam::123456789012:role/skaal-greet"
    env = _aws_env(
        identities={"login": IdentityOverride(existing_arn=pinned_arn)},
    )
    bound = _plan(env, identity_slug="login")
    _, iam = _install_stubs(monkeypatch)

    preflight_aws_target(bound, env)

    put_calls = [c for c in iam.simulate_calls if c["ActionNames"] == ("iam:PutRolePolicy",)]
    assert put_calls, "expected an iam:PutRolePolicy simulation against the pinned ARN"
    assert pinned_arn in put_calls[0]["ResourceArns"]
    # No fresh-role identity remains, so CreateRole should not have been simulated.
    assert not any(c["ActionNames"] == ("iam:CreateRole",) for c in iam.simulate_calls)


def test_preflight_blocks_when_put_role_policy_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    pinned_arn = "arn:aws:iam::123456789012:role/skaal-greet"
    env = _aws_env(identities={"login": IdentityOverride(existing_arn=pinned_arn)})
    bound = _plan(env, identity_slug="login")
    _install_stubs(monkeypatch, iam=_StubIAMClient(denied={"iam:PutRolePolicy"}))

    with pytest.raises(SkaalDeployError, match=r"iam:PutRolePolicy"):
        preflight_aws_target(bound, env)


def test_preflight_blocks_when_storage_create_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _aws_env()
    bound = _plan(env)
    _install_stubs(monkeypatch, iam=_StubIAMClient(denied={"dynamodb:CreateTable"}))

    with pytest.raises(SkaalDeployError, match=r"dynamodb:CreateTable"):
        preflight_aws_target(bound, env)


def test_preflight_aggregates_blocking_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed preflight reports every blocking issue, not just the first."""
    env = _aws_env()
    bound = _plan(env)
    _install_stubs(
        monkeypatch,
        iam=_StubIAMClient(denied={"iam:CreateRole", "dynamodb:CreateTable"}),
    )

    with pytest.raises(SkaalDeployError) as excinfo:
        preflight_aws_target(bound, env)
    message = str(excinfo.value)
    assert "iam:CreateRole" in message
    assert "dynamodb:CreateTable" in message


def test_preflight_skips_check_when_simulate_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """A simulate RPC failure cannot itself be a false-positive block."""
    env = _aws_env()
    bound = _plan(env)
    _install_stubs(monkeypatch, iam=_StubIAMClient(simulate_raises=RuntimeError("AccessDenied")))

    # No blocking findings — the deploy itself will surface the real error.
    report = preflight_aws_target(bound, env)
    assert report.blocking == ()


def test_preflight_warns_when_rds_service_linked_role_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = _aws_env()
    bound = _plan(env, with_postgres=True)
    _install_stubs(
        monkeypatch,
        iam=_StubIAMClient(service_linked_role_present=False),
    )

    emitted: list[str] = []
    report = preflight_aws_target(bound, env, on_output=emitted.append)
    warnings = report.warnings
    assert warnings
    assert any(f.code == "aws.rds.service_linked_role" for f in warnings)
    assert report.blocking == ()
    # Warnings are routed through the caller's hook, not printed directly.
    assert any("aws.rds.service_linked_role" in line for line in emitted)


def test_preflight_skips_rds_check_when_no_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _aws_env()
    bound = _plan(env)
    _, iam = _install_stubs(monkeypatch)

    preflight_aws_target(bound, env)

    assert iam.get_role_calls == []


def test_preflight_finding_is_frozen() -> None:
    finding = PreflightFinding(severity="warning", code="x", message="y")
    with pytest.raises(Exception):
        finding.severity = "blocking"  # type: ignore[misc]
