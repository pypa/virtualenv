from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING

import pytest
from python_discovery import PythonInfo

from virtualenv.create.via_global_ref.builtin.cpython.cpython3 import CPython3Posix
from virtualenv.create.via_global_ref.builtin.cpython.mac_os import CPython3macOsFramework
from virtualenv.create.via_global_ref.builtin.ref import PathRefToDest, RefWhen
from virtualenv.info import fs_supports_symlink

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import CollectSources

    from tests.types import MakeInterpreter


def test_shared_lib_included(tmp_path: Path, collect_sources: CollectSources) -> None:
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    (lib_dir / "libpython3.14.so").touch()
    sources = collect_sources({"Py_ENABLE_SHARED": 1, "INSTSONAME": "libpython3.14.so", "LIBDIR": str(lib_dir)})
    shared_refs = _shared_lib_copy_refs(sources)
    assert len(shared_refs) == 1
    assert shared_refs[0].src.name == "libpython3.14.so"


def _shared_lib_copy_refs(sources: list[PathRefToDest]) -> list[PathRefToDest]:
    return [s for s in sources if isinstance(s, PathRefToDest) and s.when == RefWhen.COPY]


def test_shared_lib_excluded_when_static(collect_sources: CollectSources) -> None:
    sources = collect_sources({"Py_ENABLE_SHARED": 0})
    assert _shared_lib_copy_refs(sources) == []


def test_shared_lib_excluded_when_no_lib_name(collect_sources: CollectSources) -> None:
    sources = collect_sources({"Py_ENABLE_SHARED": 1})
    assert _shared_lib_copy_refs(sources) == []


def test_shared_lib_excluded_when_no_lib_dir(collect_sources: CollectSources) -> None:
    sources = collect_sources({"Py_ENABLE_SHARED": 1, "INSTSONAME": "libpython3.14.so"})
    assert _shared_lib_copy_refs(sources) == []


def test_shared_lib_excluded_when_file_missing(tmp_path: Path, make_interpreter: MakeInterpreter) -> None:
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    interpreter = make_interpreter(
        sysconfig_vars={
            "Py_ENABLE_SHARED": 1,
            "INSTSONAME": "libpython3.14.so",
            "LIBDIR": str(lib_dir),
            "PYTHONFRAMEWORK": "",
        },
        prefix=str(tmp_path),
    )
    interpreter.system_executable = str(tmp_path / "bin" / "python3")
    sources = list(CPython3Posix.sources(interpreter))
    assert _shared_lib_copy_refs(sources) == []


@pytest.mark.parametrize(
    ("lib_dir", "files", "copied"),
    [
        pytest.param("build/lib", ["build/lib"], [], id="build-time-lib-dir-only"),
        pytest.param("build/lib", ["build/lib", "installed/lib"], ["installed/lib"], id="moved-installation"),
        pytest.param("installed/../build/lib", ["build/lib"], [], id="lib-dir-climbing-out"),
        pytest.param(
            "installed/lib/x86_64-linux-gnu",
            ["installed/lib", "installed/lib/x86_64-linux-gnu"],
            ["installed/lib/x86_64-linux-gnu"],
            id="lib-dir-below-prefix",
        ),
    ],
)
def test_shared_lib_only_from_below_prefix(
    tmp_path: Path, make_interpreter: MakeInterpreter, lib_dir: str, files: list[str], copied: list[str]
) -> None:
    (tmp_path / "installed").mkdir()
    for folder in files:
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / folder / "libpython3.14.so").touch()
    sources = _sources(make_interpreter, tmp_path / lib_dir, tmp_path / "installed")
    expected = [(tmp_path / folder / "libpython3.14.so").resolve() for folder in copied]
    assert [ref.src for ref in _shared_lib_copy_refs(sources)] == expected


def _sources(make_interpreter: MakeInterpreter, lib_dir: Path, prefix: Path) -> list[PathRefToDest]:
    interpreter = make_interpreter(
        sysconfig_vars={
            "Py_ENABLE_SHARED": 1,
            "INSTSONAME": "libpython3.14.so",
            "LIBDIR": str(lib_dir),
            "PYTHONFRAMEWORK": "",
        },
        prefix=str(prefix),
    )
    interpreter.system_executable = str(prefix / "bin" / "python3")
    return list(CPython3Posix.sources(interpreter))


@pytest.mark.skipif(not fs_supports_symlink(), reason="requires directory symlinks")
def test_shared_lib_with_linked_prefix(tmp_path: Path, make_interpreter: MakeInterpreter) -> None:
    (lib_dir := tmp_path / "python-3.14.0" / "lib").mkdir(parents=True)
    (lib_dir / "libpython3.14.so").touch()
    (prefix := tmp_path / "python").symlink_to(lib_dir.parent, target_is_directory=True)
    sources = _sources(make_interpreter, lib_dir, prefix)
    assert [ref.src for ref in _shared_lib_copy_refs(sources)] == [(lib_dir / "libpython3.14.so").resolve()]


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
