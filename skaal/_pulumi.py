"""Shared Pulumi backend defaults used by `skaal.api` and the CLI verbs.

Lives at the top level of the package so the API (which drives Pulumi)
and the CLI verbs (which only render) can both depend on it without the
CLI becoming the owner of a helper the API needs.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path


def pulumi_backend_url_for_dir(state_dir: Path) -> str:
    """Return a Pulumi filestate backend URL for `state_dir`.

    Pulumi's Windows filestate parsing expects `file://C:/...`; the more
    RFC-strict `Path.as_uri()` form (`file:///C:/...`) is misparsed there
    as `C:\\C:\\...`.
    """
    resolved = state_dir.resolve()
    if os.name == "nt":
        return f"file://{resolved.as_posix()}"
    return resolved.as_uri()


def apply_pulumi_defaults(notify: Callable[[str], None] | None = None) -> None:
    """Set sensible Pulumi defaults so first-time deploys work out of the box.

    - ``PULUMI_CONFIG_PASSPHRASE``: defaults to an empty string. Pulumi
      refuses to create or open a stack without one when using a passphrase-
      encrypted backend; the empty string is the conventional "no encryption"
      value for local state.
    - ``PULUMI_BACKEND_URL``: defaults to a project-local file backend at
      ``./.skaal/pulumi-state``. The local backend is selected unless the
      user has *both* an existing Pulumi Cloud login
      (``~/.pulumi/credentials.json``) and a non-empty
      ``PULUMI_ACCESS_TOKEN`` — credentials alone are not a reliable signal
      because ``pulumi/actions@v6`` creates the file even when no token is
      provided, which would otherwise route ``skaal destroy`` to a backend
      it cannot authenticate against. Once a project has any state under
      ``./.skaal/pulumi-state`` we stay on the local backend regardless,
      so destroy always finds the stack that deploy created.

    Both are applied with ``setdefault`` so caller-provided values win.

    Args:
        notify: Optional sink for the one informational line emitted when
            the local filestate backend is activated. The CLI passes
            ``console.print``; the programmatic API typically omits it.
    """
    if "PULUMI_CONFIG_PASSPHRASE" not in os.environ:
        os.environ["PULUMI_CONFIG_PASSPHRASE"] = ""
    if "PULUMI_BACKEND_URL" not in os.environ:
        state_dir = (Path.cwd() / ".skaal" / "pulumi-state").resolve()
        credentials = Path.home() / ".pulumi" / "credentials.json"
        cloud_token = os.environ.get("PULUMI_ACCESS_TOKEN", "").strip()
        use_local = state_dir.exists() or not (credentials.exists() and cloud_token)
        if use_local:
            state_dir.mkdir(parents=True, exist_ok=True)
            os.environ["PULUMI_BACKEND_URL"] = pulumi_backend_url_for_dir(state_dir)
            if notify is not None:
                notify(
                    f"[dim]Pulumi state → {state_dir} (set PULUMI_BACKEND_URL to override).[/dim]"
                )


__all__ = ["apply_pulumi_defaults", "pulumi_backend_url_for_dir"]
