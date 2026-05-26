"""Console-script entrypoint for the optional Skaal CLI surface."""

from __future__ import annotations


def main() -> None:
    """Run the Typer CLI or raise a clean missing-extra message."""
    try:
        from skaal.cli.main import app
    except ModuleNotFoundError as exc:
        if exc.name in {"rich", "typer"}:
            raise SystemExit(
                "The `skaal` CLI requires the 'cli' extra. "
                "Install it with `pip install 'skaal[cli]'`."
            ) from exc
        raise

    app()


__all__ = ["main"]
