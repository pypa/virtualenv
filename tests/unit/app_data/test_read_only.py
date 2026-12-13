from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Final
from zipfile import ZipFile

import pytest

from virtualenv.app_data import ReadOnlyAppData
from virtualenv.version import __version__

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_mock import MockerFixture

    from virtualenv.app_data.base import AppData


def test_read_only_app_data_refuses_update_log_with_a_reason(tmp_path: Path) -> None:
    with pytest.raises(NotImplementedError, match=r"^read-only app data does not keep an embed update log$"):
        ReadOnlyAppData(str(tmp_path)).embed_update_log("pip", "3.12")


def test_read_only_app_data_refuses_wheel_house(tmp_path: Path) -> None:
    app_data: Final[ReadOnlyAppData] = ReadOnlyAppData(str(tmp_path))
    scoped: Final[AppData] = app_data.for_wheel_index({"PIP_INDEX_URL": "https://mirror.example/simple"})

    for store in (app_data, scoped):
        with pytest.raises(RuntimeError, match=r"^read-only app data does not support writing to the wheel house$"):
            _ = store.house

    assert (isinstance(scoped, ReadOnlyAppData), app_data.read_only, scoped.read_only, list(tmp_path.iterdir())) == (
        True,
        True,
        True,
        [],
    )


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
    mocker: MockerFixture,
    destination: Callable[[Path], Path | Callable[[], Path] | None],
    expected_folder: Callable[[Path, Path], Path],
) -> None:
    archive: Final[Path] = tmp_path / "virtualenv.pyz"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("pkg/sample.py", b"payload")
    mocker.patch("virtualenv.util.zipapp.ROOT", str(archive))
    mocker.patch("virtualenv.app_data.base.IS_ZIPAPP", True)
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
        stack.enter_context(app_data.ensure_extracted(archive / "pkg/sample.py", to_folder))

    assert (expected.exists(), list(cache.iterdir()), target.exists()) == (False, [], False)

    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"cached")
    with app_data.ensure_extracted(archive / "pkg/sample.py", to_folder) as extracted:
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
