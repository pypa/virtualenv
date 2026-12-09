from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING

from python_discovery import PythonInfo

from virtualenv.create.via_global_ref.builtin.cpython.mac_os import CPython3macOsFramework
from virtualenv.create.via_global_ref.builtin.ref import ExePathRefToDest, PathRefToDest

if TYPE_CHECKING:
    from pathlib import Path


def test_framework_sources_use_system_prefix_from_venv(tmp_path: Path) -> None:
    framework_root = tmp_path / "Python3.framework" / "Versions" / "3.14"
    framework_exe = framework_root / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    framework_exe.parent.mkdir(parents=True)
    framework_exe.touch()
    framework_lib = framework_root / "Python3"
    framework_lib.touch()
    (framework_root / "bin").mkdir()
    (framework_root / "bin" / "python3").touch()

    outer_venv = tmp_path / "outer-venv"
    outer_venv.mkdir()

    interpreter = copy(PythonInfo.current())
    interpreter.os = "posix"
    interpreter.platform = "darwin"
    interpreter.implementation = "CPython"
    interpreter.prefix = str(outer_venv)
    interpreter.exec_prefix = str(outer_venv)
    interpreter.base_prefix = str(framework_root)
    interpreter.base_exec_prefix = str(framework_root)
    interpreter.real_prefix = None
    interpreter.executable = str(outer_venv / "bin" / "python3")
    interpreter.system_executable = str(framework_root / "bin" / "python3")
    interpreter.sysconfig_vars = {**interpreter.sysconfig_vars, "PYTHONFRAMEWORK": "Python3", "Py_ENABLE_SHARED": 0}

    sources = list(CPython3macOsFramework.sources(interpreter))
    exe_srcs = [ref.src for ref in sources if isinstance(ref, ExePathRefToDest)]
    lib_srcs = [ref.src for ref in sources if isinstance(ref, PathRefToDest) and not isinstance(ref, ExePathRefToDest)]

    assert exe_srcs == [framework_exe]
    assert lib_srcs == [framework_lib]
    meta = CPython3macOsFramework.can_create(interpreter)
    assert meta is not None
    assert meta.error is None
