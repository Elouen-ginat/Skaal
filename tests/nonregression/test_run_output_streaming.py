"""Tests for the non-regression subprocess wrapper."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.nonregression.conftest import _run


def _write_script(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")


def test_run_streams_and_captures_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "emit.py"
    _write_script(
        script,
        "import sys\nprint('hello from stdout')\nprint('hello from stderr', file=sys.stderr)\n",
    )

    completed = _run([sys.executable, str(script)], cwd=tmp_path, timeout=10)
    captured = capsys.readouterr()

    assert completed.stdout == "hello from stdout\n"
    assert completed.stderr == "hello from stderr\n"
    assert captured.out == "hello from stdout\n"
    assert captured.err == "hello from stderr\n"


def test_run_attaches_output_when_command_fails(tmp_path: Path) -> None:
    script = tmp_path / "fail.py"
    _write_script(
        script,
        "import sys\nprint('about to fail')\nprint('boom', file=sys.stderr)\nraise SystemExit(7)\n",
    )

    with pytest.raises(subprocess.CalledProcessError) as exc_info:
        _run([sys.executable, str(script)], cwd=tmp_path, timeout=10)

    exc = exc_info.value
    assert exc.returncode == 7
    assert exc.output == "about to fail\n"
    assert exc.stderr == "boom\n"
    assert any("about to fail" in note for note in exc.__notes__)
    assert any("boom" in note for note in exc.__notes__)
