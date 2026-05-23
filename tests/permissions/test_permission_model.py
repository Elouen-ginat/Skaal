from __future__ import annotations

from skaal.permissions.verbs import Permission, PermissionSet, PermissionVerb


def test_permission_accepts_resource_id_string() -> None:
    permission = Permission(verb=PermissionVerb.READ, target="demo.app:Sessions")

    assert permission.target == "demo.app:Sessions"


def test_permission_set_dedupes_and_groups_by_target() -> None:
    permissions = PermissionSet(
        permissions=(
            Permission(verb=PermissionVerb.WRITE, target="demo.app:Sessions"),
            Permission(verb=PermissionVerb.READ, target="demo.app:Sessions"),
            Permission(verb=PermissionVerb.WRITE, target="demo.app:Sessions"),
        )
    )

    assert permissions.permissions == (
        Permission(verb=PermissionVerb.READ, target="demo.app:Sessions"),
        Permission(verb=PermissionVerb.WRITE, target="demo.app:Sessions"),
    )
    assert permissions.by_target() == {
        "demo.app:Sessions": frozenset({PermissionVerb.READ, PermissionVerb.WRITE})
    }
