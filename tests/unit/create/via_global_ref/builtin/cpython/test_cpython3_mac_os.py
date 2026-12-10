from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING

from python_discovery import PythonInfo

from virtualenv.create.via_global_ref.builtin.cpython.mac_os import CPython3macOsFramework

if TYPE_CHECKING:
    from pathlib import Path


def test_framework_sources_use_system_prefix_from_venv(tmp_path: Path) -> None:
    framework = tmp_path / "Python3.framework" / "Versions" / "Current"
    executable = framework / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    executable.parent.mkdir(parents=True)
    executable.touch()
    (framework / "Python3").touch()

    interpreter = copy(PythonInfo.current())
    interpreter.os = "posix"
    interpreter.platform = "darwin"
    interpreter.implementation = "CPython"
    interpreter.prefix = str(tmp_path / "venv")
    interpreter.real_prefix = None
    interpreter.base_prefix = str(framework)
    interpreter.system_executable = str(framework / "bin" / "python3")
    interpreter.sysconfig_vars = {**interpreter.sysconfig_vars, "PYTHONFRAMEWORK": "Python3"}

    meta = CPython3macOsFramework.can_create(interpreter)
    assert meta is not None
    assert meta.error is None
    assert {source.src for source in meta.sources} == {executable, framework / "Python3"}
