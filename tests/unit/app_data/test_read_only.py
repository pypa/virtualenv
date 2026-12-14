from __future__ import annotations

import json
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from python_discovery import PythonInfo

from virtualenv.app_data import AppDataDiskFolder, ReadOnlyAppData
from virtualenv.version import __version__

if TYPE_CHECKING:
    from collections.abc import Callable


def test_read_only_app_data_refuses_update_log_with_a_reason(tmp_path: Path) -> None:
    with pytest.raises(NotImplementedError, match=r"^read-only app data does not keep an embed update log$"):
        ReadOnlyAppData(str(tmp_path)).embed_update_log("pip", "3.12")


@pytest.mark.parametrize(
    ("destination", "expected_folder"),
    [
        pytest.param(lambda _target: None, lambda cache, _target: cache / "unzip" / __version__, id="default"),
        pytest.param(lambda target: target, lambda _cache, target: target, id="path"),
        pytest.param(lambda target: lambda: target, lambda _cache, target: target, id="factory"),
    ],
)
def test_read_only_app_data_extract_refuses_missing_and_reuses_existing(
    tmp_path: Path,
    destination: Callable[[Path], Path | Callable[[], Path] | None],
    expected_folder: Callable[[Path, Path], Path],
) -> None:
    archive: Final[Path] = tmp_path / "virtualenv.pyz"
    cache: Final[Path] = tmp_path / "cache"
    cache.mkdir()
    target: Final[Path] = tmp_path / "out"
    to_folder = destination(target)
    expected: Final[Path] = expected_folder(cache, target) / "sample.py"
    app_data: Final[ReadOnlyAppData] = ReadOnlyAppData(str(cache))

    with (
        ExitStack() as stack,
        pytest.raises(RuntimeError, match=r"^read-only app data does not contain extracted file "),
    ):
        stack.enter_context(app_data.extract(archive / "pkg/sample.py", to_folder))

    assert (expected.exists(), list(cache.iterdir()), target.exists()) == (False, [], False)

    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"cached")
    with app_data.extract(archive / "pkg/sample.py", to_folder) as extracted:
        assert (extracted, extracted.read_bytes(), sorted(expected.parent.iterdir())) == (
            expected,
            b"cached",
            [expected],
        )


def test_read_only_app_data_py_info_refuses_remove(tmp_path: Path) -> None:
    store = ReadOnlyAppData(str(tmp_path)).py_info(Path("python"))
    store.file.parent.mkdir(parents=True)
    store.file.write_text('{"path": "python"}', encoding="utf-8")

    with pytest.raises(PermissionError, match=r"^read-only app data python info cannot be removed$"):
        store.remove()

    assert store.file.read_text(encoding="utf-8") == '{"path": "python"}'


def test_read_only_app_data_py_info_read_keeps_corrupt_file(tmp_path: Path) -> None:
    store = ReadOnlyAppData(str(tmp_path)).py_info(Path("python"))
    store.file.parent.mkdir(parents=True)
    store.file.write_text("{corrupt", encoding="utf-8")

    assert (store.read(), store.file.read_text(encoding="utf-8")) == (None, "{corrupt")


@pytest.mark.parametrize(
    "updates",
    [
        pytest.param({}, id="valid"),
        pytest.param({"st_mtime": -1}, id="stale-mtime"),
        pytest.param({"hash": "outdated"}, id="mismatched-hash"),
        pytest.param({"content": {"invalid": True}}, id="invalid-schema"),
    ],
)
def test_read_only_app_data_keeps_py_info_entry(
    tmp_path: Path, updates: dict[str, int | str | dict[str, bool]]
) -> None:
    writable = AppDataDiskFolder(str(tmp_path))
    PythonInfo.from_exe(sys.executable, cache=writable, ignore_cache=True, resolve_to_host=False)
    store = writable.py_info(Path(sys.executable).absolute())
    content = json.dumps({**store.read(), **updates})
    store.file.write_text(content, encoding="utf-8")

    result = PythonInfo.from_exe(
        sys.executable, cache=ReadOnlyAppData(str(tmp_path)), ignore_cache=True, resolve_to_host=False
    )

    assert (result.executable, store.file.read_text(encoding="utf-8")) == (sys.executable, content)
