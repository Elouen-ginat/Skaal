"""Contract tests for the closed AWS / GCP action tables."""

from __future__ import annotations

import pytest

from skaal.iam import (
    AWS_IAM_ACTIONS,
    GCP_ROLES,
    IamAction,
    actions_for,
    roles_for,
)
from skaal.permissions import PermissionVerb

# Every backend the live AWS deploy used to attach a managed `*FullAccess`
# policy for must keep at least one scoped statement under the new table —
# regressing one of these would silently drop runtime access for a
# previously-supported backend.
AWS_BACKENDS_WITH_LEGACY_FULL_ACCESS = (
    "dynamodb",
    "s3",
    "postgres",
    "redis",
    "redis-channel",
    "sqs",
    "aws-secrets-manager",
)

GCP_BACKENDS_WITH_LEGACY_PROJECT_ROLE = (
    "firestore",
    "gcs",
    "pubsub",
    "postgres",
    "bigquery",
    "gcp-secret-manager",
)


@pytest.mark.parametrize("backend", AWS_BACKENDS_WITH_LEGACY_FULL_ACCESS)
def test_aws_backend_keeps_scoped_actions(backend: str) -> None:
    assert backend in AWS_IAM_ACTIONS, f"AWS table lost coverage for {backend!r}"
    verb_map = AWS_IAM_ACTIONS[backend]
    assert verb_map, f"{backend!r} has no verb entries"
    for verb, action in verb_map.items():
        assert isinstance(action, IamAction)
        assert action.actions, f"{backend!r}/{verb.value} has no actions"
        assert not any(token.endswith(":*") for token in action.actions), (
            f"{backend!r}/{verb.value} contains a wildcard action — that defeats "
            "the point of scoped IAM"
        )


@pytest.mark.parametrize("backend", GCP_BACKENDS_WITH_LEGACY_PROJECT_ROLE)
def test_gcp_backend_keeps_role_coverage(backend: str) -> None:
    assert backend in GCP_ROLES, f"GCP table lost coverage for {backend!r}"
    verb_map = GCP_ROLES[backend]
    assert verb_map, f"{backend!r} has no verb entries"
    for verb, spec in verb_map.items():
        assert spec.role.startswith("roles/"), (
            f"{backend!r}/{verb.value} role must use the `roles/<name>` form"
        )
        assert spec.scope in {"project", "resource"}


def test_actions_for_returns_none_on_unknown_backend() -> None:
    assert actions_for("does-not-exist", PermissionVerb.READ) is None


def test_actions_for_returns_none_on_unmapped_verb() -> None:
    # Secrets only declare READ — WRITE / SUBSCRIBE / ADMIN must miss
    # rather than silently inherit a coarse default.
    assert actions_for("aws-secrets-manager", PermissionVerb.WRITE) is None
    assert actions_for("aws-secrets-manager", PermissionVerb.SUBSCRIBE) is None


def test_roles_for_returns_none_on_unknown_backend() -> None:
    assert roles_for("does-not-exist", PermissionVerb.READ) is None


def test_dynamodb_read_has_template_arn() -> None:
    action = actions_for("dynamodb", PermissionVerb.READ)
    assert action is not None
    assert action.resource_arn_template is not None
    formatted = action.resource_arn_template.format(
        region="us-east-1", account_id="123456789012", slug="sessions"
    )
    assert formatted == "arn:aws:dynamodb:us-east-1:123456789012:table/sessions"


def test_pubsub_subscribe_uses_subscriber_role() -> None:
    spec = roles_for("pubsub", PermissionVerb.SUBSCRIBE)
    assert spec is not None
    assert spec.role == "roles/pubsub.subscriber"


def test_no_full_access_in_aws_actions() -> None:
    """No statement should still grant a `*FullAccess`-equivalent action."""
    leaked: list[str] = []
    for backend, verbs in AWS_IAM_ACTIONS.items():
        for verb, action in verbs.items():
            for token in action.actions:
                _service, _, op = token.partition(":")
                if op == "*":
                    leaked.append(f"{backend}/{verb.value}: {token}")
    assert not leaked, f"wildcard actions leaked back into the table: {leaked}"
