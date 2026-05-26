"""AWS deploy preflight (ADR 043 §6.3).

Runs before `pulumi up` to catch the class of failures that surface as
opaque mid-deploy errors: the caller can't `sts:GetCallerIdentity`, can't
`iam:CreateRole` for the Lambda identities Skaal will provision, can't
`iam:PutRolePolicy` against a pre-existing role the env pinned via
``Environment.identities``, or is missing the storage-service `Create*`
permission for one of the backends in the plan. When Postgres is in the
plan, also verifies the RDS service-linked role exists.

Blocking findings raise `SkaalDeployError`; warnings are emitted through
the optional `on_output` hook and let the deploy continue. The hook
itself owns rendering (Rich, plain print, logging, …) — this module
never imports `rich`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

from skaal._optional import SkaalExtra, optional_import
from skaal.errors import SkaalDeployError
from skaal.iam.identity import RuntimeIdentity
from skaal.iam.planner import plan_identities
from skaal.resources import BoundPlan, Environment

OutputHook: TypeAlias = "Callable[[str], None] | None"

# `boto3` carries no first-party stubs and the optional-extras `mypy-boto3-*`
# stubs aren't an install-time guarantee, so the STS / IAM clients are typed
# as `Any` here. The deploy-time call surface is narrow (three RPCs).
STSClient = Any
IAMClient = Any

__all__ = [
    "PreflightFinding",
    "PreflightReport",
    "preflight_aws_target",
]


Severity = Literal["blocking", "warning"]


class PreflightFinding(BaseModel):
    """One observation from the AWS preflight pass."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    severity: Severity
    code: str
    message: str


class PreflightReport(BaseModel):
    """The collected findings of one preflight pass."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    findings: tuple[PreflightFinding, ...] = ()

    @property
    def blocking(self) -> tuple[PreflightFinding, ...]:
        return tuple(f for f in self.findings if f.severity == "blocking")

    @property
    def warnings(self) -> tuple[PreflightFinding, ...]:
        return tuple(f for f in self.findings if f.severity == "warning")


# Backends whose deploy requires Skaal to provision a top-level resource
# the caller must be able to create. Closed table: a plugin backend that
# wants preflight coverage adds a row here.
_STORAGE_CREATE_ACTIONS: dict[str, str] = {
    "dynamodb": "dynamodb:CreateTable",
    "s3": "s3:CreateBucket",
    "postgres": "rds:CreateDBInstance",
    "redis": "elasticache:CreateCacheCluster",
    "sqs": "sqs:CreateQueue",
    "sqs-lambda-worker": "sqs:CreateQueue",
    "aws-secrets-manager": "secretsmanager:CreateSecret",
}


def preflight_aws_target(
    bound: BoundPlan, env: Environment, *, on_output: OutputHook = None
) -> PreflightReport:
    """Pre-Pulumi checks for AWS deploys (ADR 043 §6.3).

    Blocking findings raise `SkaalDeployError` after every check has run,
    so the operator sees the full punch list at once. Warnings are
    emitted through `on_output` (when supplied) and the deploy proceeds.
    Warnings are always recorded in the returned `PreflightReport`.
    """
    sts, iam = _aws_clients(env.region)

    findings: list[PreflightFinding] = []
    caller_arn = _check_caller_identity(sts, findings)
    if caller_arn is None:
        return _finalize(findings, on_output=on_output)

    identities = _identities_with_env_overrides(bound, env)
    backends_in_plan = _backends_in_plan(bound)

    _check_iam_create_role(iam, caller_arn, identities, findings)
    _check_put_role_policy(iam, caller_arn, env, identities, findings)
    _check_storage_create_actions(iam, caller_arn, backends_in_plan, findings)
    if "postgres" in backends_in_plan:
        _check_rds_service_linked_role(iam, findings)

    return _finalize(findings, on_output=on_output)


def _finalize(findings: Sequence[PreflightFinding], *, on_output: OutputHook) -> PreflightReport:
    """Raise on blocking findings, surface warnings, return the report."""
    report = PreflightReport(findings=tuple(findings))
    blocking = report.blocking
    if blocking:
        bullets = "\n".join(f"  - {f.message}" for f in blocking)
        raise SkaalDeployError(
            "AWS deploy preflight found the following blocking issues:\n" + bullets
        )
    if on_output is not None:
        for finding in report.warnings:
            on_output(
                f"[yellow]preflight warning[/yellow] [dim]{finding.code}[/dim]: {finding.message}"
            )
    return report


def _aws_clients(region: str | None) -> tuple[STSClient, IAMClient]:
    """Return STS + IAM clients, raising a clean error when boto3 is absent."""
    boto3 = optional_import("boto3", extra=SkaalExtra.AWS, feature="AWS deploy preflight")

    sts: STSClient = boto3.client("sts", region_name=region)
    iam: IAMClient = boto3.client("iam", region_name=region)
    return sts, iam


def _check_caller_identity(sts: STSClient, findings: list[PreflightFinding]) -> str | None:
    """Verify `sts:GetCallerIdentity` and return the caller ARN.

    Returns `None` (and records a blocking finding) when the call fails;
    every other check needs the caller ARN, so the report short-circuits.
    """
    try:
        response = sts.get_caller_identity()  # pyright: ignore[reportUnknownMemberType]
    except Exception as exc:  # pragma: no cover - depends on machine auth
        findings.append(
            PreflightFinding(
                severity="blocking",
                code="aws.sts.get_caller_identity",
                message=(
                    "Could not call `sts:GetCallerIdentity`. Configure AWS credentials with "
                    "`aws configure` or set `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`. "
                    f"Underlying error: {exc}"
                ),
            )
        )
        return None

    arn = response.get("Arn") if isinstance(response, dict) else None
    if not isinstance(arn, str) or not arn:
        findings.append(
            PreflightFinding(
                severity="blocking",
                code="aws.sts.get_caller_identity",
                message="`sts:GetCallerIdentity` returned no ARN — cannot continue preflight.",
            )
        )
        return None
    return arn


def _check_iam_create_role(
    iam: IAMClient,
    caller_arn: str,
    identities: Iterable[RuntimeIdentity],
    findings: list[PreflightFinding],
) -> None:
    """Verify the caller can `iam:CreateRole` for each new identity."""
    new_roles = [i for i in identities if i.existing_principal is None]
    if not new_roles:
        return
    denied = _simulate_action(iam, caller_arn, "iam:CreateRole", resource_arns=("*",))
    if denied is None:
        return
    if denied:
        names = ", ".join(sorted(i.id for i in new_roles))
        findings.append(
            PreflightFinding(
                severity="blocking",
                code="aws.iam.create_role",
                message=(
                    f"Deploy identity {caller_arn!r} cannot `iam:CreateRole`. Skaal needs to "
                    f"create roles for these identities: {names}. Grant `iam:CreateRole` or "
                    "pin the identities to pre-existing roles on the active "
                    "`app.env(...)` declaration via `identities={...}`."
                ),
            )
        )


def _check_put_role_policy(
    iam: IAMClient,
    caller_arn: str,
    env: Environment,
    identities: Iterable[RuntimeIdentity],
    findings: list[PreflightFinding],
) -> None:
    """Verify `iam:PutRolePolicy` against each pinned `existing_arn`."""
    pinned = [i for i in identities if i.existing_principal is not None]
    if not pinned:
        return
    for identity in pinned:
        target = identity.existing_principal
        assert target is not None  # filtered above
        denied = _simulate_action(iam, caller_arn, "iam:PutRolePolicy", resource_arns=(target,))
        if denied is None:
            continue
        if denied:
            findings.append(
                PreflightFinding(
                    severity="blocking",
                    code="aws.iam.put_role_policy",
                    message=(
                        f"Deploy identity {caller_arn!r} cannot `iam:PutRolePolicy` against "
                        f"{target!r} (pinned for identity {identity.id!r} via "
                        f"`[env.{env.name}.identities]`). Grant `iam:PutRolePolicy` scoped to "
                        "that role."
                    ),
                )
            )


def _check_storage_create_actions(
    iam: IAMClient,
    caller_arn: str,
    backends_in_plan: frozenset[str],
    findings: list[PreflightFinding],
) -> None:
    """Verify the caller can `<service>:Create*` for each storage backend in scope."""
    for backend in sorted(backends_in_plan):
        action = _STORAGE_CREATE_ACTIONS.get(backend)
        if action is None:
            continue
        denied = _simulate_action(iam, caller_arn, action, resource_arns=("*",))
        if denied is None:
            continue
        if denied:
            findings.append(
                PreflightFinding(
                    severity="blocking",
                    code=f"aws.{backend}.create",
                    message=(
                        f"Deploy identity {caller_arn!r} cannot `{action}` (required for "
                        f"backend {backend!r} in this plan). Grant the action or pre-create "
                        "the resources and pin them via env overrides."
                    ),
                )
            )


def _check_rds_service_linked_role(iam: IAMClient, findings: list[PreflightFinding]) -> None:
    """Warn when the RDS service-linked role is missing.

    The first `rds:Create*` call against a fresh account auto-creates the
    service-linked role, but a follow-up Pulumi step can race the IAM
    eventual-consistency window and fail with a confusing message. Emit a
    warning so the operator can pre-create the role with a one-liner if
    they want a clean run.
    """
    try:
        iam.get_role(RoleName="AWSServiceRoleForRDS")  # pyright: ignore[reportUnknownMemberType]
    except Exception as exc:
        message = str(exc)
        if "NoSuchEntity" not in message:
            return
        findings.append(
            PreflightFinding(
                severity="warning",
                code="aws.rds.service_linked_role",
                message=(
                    "The RDS service-linked role `AWSServiceRoleForRDS` is not yet provisioned "
                    "in this account. Pulumi will create it on first deploy but may race the "
                    "IAM propagation window. Pre-create it with `aws iam "
                    "create-service-linked-role --aws-service-name rds.amazonaws.com` to skip "
                    "the race."
                ),
            )
        )


def _simulate_action(
    iam: IAMClient,
    caller_arn: str,
    action: str,
    *,
    resource_arns: Sequence[str],
) -> bool | None:
    """Return True if the action is denied, False if allowed, None on RPC error.

    A simulate-side RPC error means we cannot decide the verdict, so the
    check is skipped (no false positive). The CLI sees the actual error
    when the deploy itself reaches the API.
    """
    try:
        response: dict[str, Any] = iam.simulate_principal_policy(  # pyright: ignore[reportUnknownMemberType]
            PolicySourceArn=caller_arn,
            ActionNames=[action],
            ResourceArns=list(resource_arns),
        )
    except Exception:
        return None

    results = response.get("EvaluationResults") or []
    for entry in results:
        decision = entry.get("EvalDecision") if isinstance(entry, dict) else None
        if decision == "allowed":
            return False
    return True


def _identities_with_env_overrides(
    bound: BoundPlan, env: Environment
) -> tuple[RuntimeIdentity, ...]:
    """Apply `env.identities[<id>].existing_arn` onto the planned identities.

    Mirrors what `LambdaSynth` does at synth time so the preflight evaluates
    the same role topology Pulumi will see.
    """
    identities = plan_identities(bound)
    if not env.identities:
        return identities
    result: list[RuntimeIdentity] = []
    for identity in identities:
        override = env.identities.get(identity.id)
        if override is not None and override.existing_arn is not None:
            identity = identity.model_copy(update={"existing_principal": override.existing_arn})
        result.append(identity)
    return tuple(result)


def _backends_in_plan(bound: BoundPlan) -> frozenset[str]:
    """Return the set of non-external backend names referenced in the plan."""
    return frozenset(r.backend for r in bound.resources if not r.external)
