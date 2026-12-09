from __future__ import annotations

import json
import os
from contextlib import suppress
from pathlib import Path
from stat import S_IMODE
from typing import TYPE_CHECKING, Final

import pytest

from virtualenv.app_data import AppDataDiskFolder
from virtualenv.info import IS_WIN

if TYPE_CHECKING:
    from typing import TextIO

    from pytest_mock import MockerFixture, MockType

    from virtualenv.app_data.via_disk_folder import JSONStoreDisk

_OLD: Final[dict[str, list[str]]] = {"versions": ["old"]}
_NEW: Final[dict[str, list[str]]] = {"versions": ["new"]}


def test_json_store_read_during_write_keeps_old_content(store: JSONStoreDisk, mocker: MockerFixture) -> None:
    open_file = Path.open
    seen: Final[list[dict[str, list[str]] | None]] = []

    def open_then_read(path: Path, mode: str = "r", **kwargs: str | None) -> TextIO:
        file_handler = open_file(path, mode, **kwargs)
        if mode != "r":
            # another process reads the store once the writer opened its output, before it wrote anything
            seen.append(store.read())
        return file_handler

    mocker.patch.object(Path, "open", open_then_read)

    store.write(_NEW)

    assert (seen, store.read(), _files(store)) == ([_OLD], _NEW, ["pip.json"])


def _files(store: JSONStoreDisk) -> list[str]:
    return sorted(path.name for path in store.file.parent.iterdir())


@pytest.fixture
def store(tmp_path: Path) -> JSONStoreDisk:
    result: Final[JSONStoreDisk] = AppDataDiskFolder(str(tmp_path)).embed_update_log("pip", "3.14")
    result.write(_OLD)
    return result


def test_json_store_failed_write_keeps_old_content(
    store: JSONStoreDisk, mocker: MockerFixture, sleep: MockType
) -> None:
    mocker.patch("virtualenv.app_data.via_disk_folder.os.replace", autospec=True, side_effect=OSError(28, "disk full"))

    with pytest.raises(OSError, match="disk full"):
        store.write(_NEW)

    # only a refusal can end once another process lets go of the file
    assert (store.read(), _files(store), sleep.called) == (_OLD, ["pip.json"], False)


@pytest.mark.skipif(IS_WIN, reason="Windows has no POSIX mode or group")
def test_json_store_write_keeps_mode_and_group(store: JSONStoreDisk) -> None:
    # users sharing the folder must keep their access to the file, whatever the umask of the one writing it
    # a new file gets the creator's group, so move the log to another of this user's groups where the system allows it
    for gid in os.getgroups():
        if gid != store.file.stat().st_gid:
            with suppress(OSError):
                os.chown(store.file, -1, gid)
                break
    group: Final[int] = store.file.stat().st_gid
    store.file.chmod(0o664)
    umask: Final[int] = os.umask(0o077)
    try:
        store.write(_NEW)
    finally:
        os.umask(umask)

    assert (S_IMODE(store.file.stat().st_mode), store.file.stat().st_gid, store.read()) == (0o664, group, _NEW)


@pytest.mark.skipif(not IS_WIN, reason="only Windows refuses to replace a file another process has open")
def test_json_store_write_waits_for_reader(store: JSONStoreDisk, mocker: MockerFixture) -> None:
    with store.file.open(encoding="utf-8") as reader:
        sleep: Final[MockType] = mocker.patch(
            "virtualenv.app_data.via_disk_folder.sleep", autospec=True, side_effect=lambda _: reader.close()
        )
        store.write(_NEW)

    assert (store.read(), sleep.called) == (_NEW, True)


@pytest.mark.skipif(not IS_WIN, reason="only Windows refuses to open a file another process is replacing")
def test_json_store_read_waits_for_writer(store: JSONStoreDisk, mocker: MockerFixture, sleep: MockType) -> None:
    mocker.patch.object(Path, "read_text", autospec=True, side_effect=[PermissionError(13, "in use"), json.dumps(_NEW)])

    assert (store.read(), sleep.call_count) == (_NEW, 1)


@pytest.fixture
def sleep(mocker: MockerFixture) -> MockType:
    return mocker.patch("virtualenv.app_data.via_disk_folder.sleep", autospec=True)


def test_json_store_denied_read_gives_up_soon(store: JSONStoreDisk, mocker: MockerFixture, sleep: MockType) -> None:
    mocker.patch.object(Path, "read_text", autospec=True, side_effect=PermissionError(13, "denied"))

    # other systems never refuse an open for a replace, so there every refusal is final
    assert (store.read(), sleep.called, _slept(sleep) <= 0.15) == (None, IS_WIN, True)


def _slept(sleep: MockType) -> float:
    return sum(call.args[0] for call in sleep.call_args_list)


def test_json_store_denied_replace_gives_up(store: JSONStoreDisk, mocker: MockerFixture, sleep: MockType) -> None:
    mocker.patch(
        "virtualenv.app_data.via_disk_folder.os.replace", autospec=True, side_effect=PermissionError(13, "denied")
    )

    with pytest.raises(PermissionError, match="denied"):
        store.write(_NEW)

    assert (sleep.called, _slept(sleep) <= 1.1, store.read(), _files(store)) == (IS_WIN, True, _OLD, ["pip.json"])


def test_json_store_unwritable_folder_fails_at_once(
    store: JSONStoreDisk, mocker: MockerFixture, sleep: MockType
) -> None:
    mocker.patch.object(Path, "open", autospec=True, side_effect=PermissionError(13, "denied"))

    with pytest.raises(PermissionError, match="denied"):
        store.write(_NEW)

    assert not sleep.called


@pytest.mark.skipif(not IS_WIN, reason="only Windows limits the length of a path to MAX_PATH")
def test_json_store_write_at_path_limit(tmp_path: Path) -> None:
    # MAX_PATH leaves 259 characters for a path, which fits the stored name but not the longer temporary one
    short: Final[Path] = AppDataDiskFolder(str(tmp_path)).embed_update_log("pip", "3.14").file
    folder: Final[Path] = tmp_path / ("d" * (254 - len(str(short))))
    store: Final[JSONStoreDisk] = AppDataDiskFolder(str(folder)).embed_update_log("pip", "3.14")

    store.write(_NEW)

    assert (len(str(store.file)), store.read(), _files(store)) == (255, _NEW, ["pip.json"])


def test_extract_accepts_path_and_callable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    extracted: list[tuple[Path, Path]] = []

    def fake_extract(src: Path, dest: Path) -> None:
        extracted.append((src, dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("ok", encoding="utf-8")

    monkeypatch.setattr("virtualenv.app_data.via_disk_folder.extract", fake_extract)
    app_data = AppDataDiskFolder(str(tmp_path / "cache"))
    src = Path("pkg/sample.py")

    target_path = tmp_path / "out_path"
    with app_data.extract(src, target_path) as dest:
        assert dest == target_path / "sample.py"
        assert dest.read_text(encoding="utf-8") == "ok"

    target_callable = tmp_path / "out_callable"
    with app_data.extract(src, lambda: target_callable) as dest:
        assert dest == target_callable / "sample.py"
        assert dest.read_text(encoding="utf-8") == "ok"

    assert extracted == [(src, target_path / "sample.py"), (src, target_callable / "sample.py")]
