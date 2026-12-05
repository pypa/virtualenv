from __future__ import annotations

from typing import TYPE_CHECKING
from zipfile import ZipFile

import pytest

from virtualenv import cli_run
from virtualenv.info import IS_PYPY
from virtualenv.util.subprocess import run_cmd

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.graalpy
@pytest.mark.skipif(IS_PYPY, reason="setuptools distutils patching does not work")
def test_app_data_pinning(tmp_path: Path) -> None:
    with ZipFile(tmp_path / "setuptools-1.0-py3-none-any.whl", "w") as archive:
        archive.writestr("setuptools-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: setuptools\nVersion: 1.0\n")
        archive.writestr(
            "setuptools-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        archive.writestr("setuptools-1.0.dist-info/RECORD", "")
    result = cli_run([
        str(tmp_path / "env"),
        "--setuptools",
        "1.0",
        "--extra-search-dir",
        str(tmp_path),
        "--activators",
        "",
        "--seeder",
        "app-data",
        "--no-periodic-update",
        "--no-download",
    ])
    code, out, _ = run_cmd([str(result.creator.script("pip")), "list", "--disable-pip-version-check"])
    assert (code, ["setuptools", "1.0"] in [line.split() for line in out.splitlines()]) == (0, True)
