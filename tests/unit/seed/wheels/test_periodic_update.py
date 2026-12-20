from __future__ import annotations

import configparser
import hashlib
import json
import logging
import os
import subprocess
import sys
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from itertools import zip_longest
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns
from textwrap import dedent, indent
from threading import Event, Thread, current_thread
from types import MappingProxyType
from typing import TYPE_CHECKING, Final
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

import pytest

from virtualenv import cli_run
from virtualenv.app_data import AppDataDiskFolder, ReadOnlyAppData, TempAppData
from virtualenv.app_data.via_disk_folder import JSONStoreDisk
from virtualenv.info import ROOT
from virtualenv.seed.wheels import Wheel
from virtualenv.seed.wheels.embed import BUNDLE_SUPPORT, MIN, get_embed_wheel
from virtualenv.seed.wheels.periodic_update import (
    NewVersion,
    UnverifiedWheelError,
    UpdateLog,
    add_wheel_to_update_log,
    do_update,
    dump_datetime,
    manual_upgrade,
    periodic_update,
    release_date_for_wheel_path,
    trigger_update,
    verify_wheel_digest,
)
from virtualenv.util.subprocess import CREATE_NO_WINDOW

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from http.client import HTTPResponse
    from ssl import SSLContext

    from pytest_mock import MockerFixture, MockType

    from virtualenv.app_data.base import AppData
    from virtualenv.app_data.via_disk_folder import EmbedDistributionUpdateStoreDisk


@pytest.fixture(autouse=True)
def _clear_pypi_info_cache() -> Generator[None, None, None]:
    from virtualenv.seed.wheels.periodic_update import _PYPI_CACHE  # ruff:ignore[import-outside-top-level, import-private-name]  # simplint: ignore[private-import-path]  # test cache  # fmt: skip

    _PYPI_CACHE.clear()
    yield
    # the mocked responses must not leak into later tests that verify real downloads in this process
    _PYPI_CACHE.clear()


@pytest.fixture
def retry_sleep(mocker: MockerFixture) -> MockType:
    return mocker.patch("virtualenv.seed.wheels.periodic_update.sleep", autospec=True)


def test_manual_upgrade(session_app_data, caplog, mocker, for_py_version) -> None:
    wheel = get_embed_wheel("pip", for_py_version)
    new_version = NewVersion(
        wheel.path,
        datetime.now(tz=timezone.utc),
        datetime.now(tz=timezone.utc) - timedelta(days=20),
        "manual",
    )

    def _do_update(distribution, **_kwargs):
        if distribution == "pip":
            return [new_version]
        return []

    do_update_mock = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.do_update", side_effect=_do_update, autospec=True
    )
    result = manual_upgrade(session_app_data, os.environ)

    assert result == 0
    assert "upgrade pip" in caplog.text
    assert "upgraded pip" in caplog.text
    assert " no new versions found" in caplog.text
    assert " new entries found:\n" in caplog.text
    assert "\tNewVersion(" in caplog.text
    packages = defaultdict(list)
    for args in do_update_mock.call_args_list:
        packages[args[1]["distribution"]].append(args[1]["for_py_version"])
    packages = {key: sorted(value) for key, value in packages.items()}
    versions = sorted(BUNDLE_SUPPORT.keys())
    expected = {"setuptools": versions, "pip": versions}
    assert packages == expected


def test_custom_upgrade_requires_dedicated_directory(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    app_data = AppDataDiskFolder(str(tmp_path), private=True)
    assert manual_upgrade(app_data, {"PIP_INDEX_URL": "https://packages.example/simple"}) == 1
    assert "use --app-data" in caplog.text
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "new_app_data",
    [
        pytest.param(lambda folder: ReadOnlyAppData(str(folder)), id="read-only"),
        pytest.param(lambda _: TempAppData(), id="temporary"),
    ],
)
def test_manual_upgrade_refuses_app_data_that_cannot_update(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, mocker: MockerFixture, new_app_data: Callable[[Path], AppData]
) -> None:
    do_update_mock: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.do_update", autospec=True, return_value=[]
    )
    app_data: Final[AppData] = new_app_data(tmp_path)
    try:
        assert (
            manual_upgrade(app_data, {}),
            [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR],
            do_update_mock.call_count,
        ) == (1, ["upgrading embedded wheels needs a writable --app-data folder without --read-only-app-data"], 0)
    finally:
        app_data.close()


def test_manual_upgrade_reports_failure(session_app_data, caplog, mocker) -> None:
    def _do_update(distribution, **_kwargs):
        if distribution == "pip":
            raise subprocess.CalledProcessError(1, ["pip", "download"], stderr="no index")
        return []

    mocker.patch("virtualenv.seed.wheels.periodic_update.do_update", side_effect=_do_update, autospec=True)

    result = manual_upgrade(session_app_data, os.environ)

    assert result == 1
    assert "could not upgrade pip for python" in caplog.text
    assert "no index" in caplog.text
    assert "upgraded setuptools" in caplog.text


def test_pick_periodic_update(tmp_path, mocker, for_py_version, session_app_data) -> None:
    embed, current = get_embed_wheel("setuptools", "3.6"), get_embed_wheel("setuptools", for_py_version)
    copy2(current.path, session_app_data.house / current.name)
    mocker.patch("virtualenv.seed.wheels.bundle.load_embed_wheel", return_value=embed, autospec=True)
    completed = datetime.now(tz=timezone.utc) - timedelta(days=29)
    u_log = UpdateLog(
        started=datetime.now(tz=timezone.utc) - timedelta(days=30),
        completed=completed,
        versions=[NewVersion(filename=current.name, found_date=completed, release_date=completed, source="periodic")],
        periodic=True,
    )
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )

    result = cli_run(
        [
            str(tmp_path),
            "--activators",
            "",
            "--no-periodic-update",
            "--no-wheel",
            "--no-pip",
            "--setuptools",
            "bundle",
        ],
    )

    assert read_dict.call_count == 1
    installed = [i.name for i in result.creator.purelib.iterdir() if i.suffix == ".dist-info"]
    assert f"setuptools-{current.version}.dist-info" in installed


def test_periodic_update_stops_at_current(mocker, session_app_data, for_py_version) -> None:
    current = get_embed_wheel("setuptools", for_py_version)

    now, completed = datetime.now(tz=timezone.utc), datetime.now(tz=timezone.utc) - timedelta(days=29)
    u_log = UpdateLog(
        started=completed,
        completed=completed,
        versions=[
            NewVersion(wheel_path(current, (1,)), completed, now - timedelta(days=1), "periodic"),
            NewVersion(current.name, completed, now - timedelta(days=2), "periodic"),
            NewVersion(wheel_path(current, (-1,)), completed, now - timedelta(days=30), "periodic"),
        ],
        periodic=True,
    )
    mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True)

    result = periodic_update("setuptools", None, for_py_version, current, [], session_app_data, False, os.environ)
    assert result.path == current.path


def wheel_path(wheel, of, pre_release=""):
    new_version = ".".join(str(i) for i in (tuple(sum(x) for x in zip_longest(wheel.version_tuple, of, fillvalue=0))))
    return wheel.name.replace(wheel.version, new_version + pre_release)


def test_periodic_update_keeps_newer_bundle(app_data: AppDataDiskFolder) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    completed: Final[datetime] = datetime.now(tz=timezone.utc) - timedelta(days=30)
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(
            completed,
            completed,
            [NewVersion(wheel_path(current, (-1,)), completed, completed, "manual")],
            True,
        ).to_dict()
    )
    assert periodic_update("pip", None, MIN, current, [], app_data, False, {}) == current


@pytest.mark.parametrize(
    ("logged", "pinned"),
    [pytest.param("26.3", "26.3.0", id="pin-trailing-zero"), pytest.param("26.3.0", "26.3", id="wheel-trailing-zero")],
)
def test_periodic_update_pinned_matches_equal_version(app_data: AppDataDiskFolder, logged: str, pinned: str) -> None:
    completed: Final[datetime] = datetime.now(tz=timezone.utc) - timedelta(days=30)
    filename: Final[str] = f"pip-{logged}-py3-none-any.whl"
    (app_data.house / filename).touch()
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(completed, completed, [NewVersion(filename, completed, completed, "manual")], True).to_dict()
    )
    result: Final[Wheel | None] = periodic_update("pip", pinned, MIN, None, [], app_data, False, {})
    assert result is not None
    assert result.name == filename


def test_do_update_ignores_download_below_bundle(app_data: AppDataDiskFolder, mocker: MockerFixture) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    mocker.patch(
        "virtualenv.seed.wheels.acquire.download_wheel",
        autospec=True,
        return_value=Wheel(Path(wheel_path(current, (-1,)))),
    )
    assert do_update("pip", MIN, str(current.path), str(app_data), [], True) == []


def test_periodic_update_latest_per_patch(mocker, session_app_data, for_py_version) -> None:
    current = get_embed_wheel("setuptools", for_py_version)
    expected_path = wheel_path(current, (0, 1, 2))
    (session_app_data.house / expected_path).touch()
    now = datetime.now(tz=timezone.utc)
    completed = now - timedelta(hours=2)
    u_log = UpdateLog(
        started=completed,
        completed=completed,
        periodic=True,
        versions=[
            NewVersion(expected_path, completed, now - timedelta(days=1), "periodic"),
            NewVersion(wheel_path(current, (0, 1, 1)), completed, now - timedelta(days=30), "periodic"),
            NewVersion(current.name, completed, now - timedelta(days=31), "periodic"),
        ],
    )
    mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True)

    result = periodic_update("setuptools", None, for_py_version, current, [], session_app_data, False, os.environ)
    assert result.path == session_app_data.house / expected_path


def test_periodic_update_latest_per_patch_prev_is_manual(mocker, session_app_data, for_py_version) -> None:
    current = get_embed_wheel("setuptools", for_py_version)
    expected_path = wheel_path(current, (0, 1, 2))
    (session_app_data.house / expected_path).touch()
    now = datetime.now(tz=timezone.utc)
    completed = now - timedelta(hours=2)
    u_log = UpdateLog(
        started=completed,
        completed=completed,
        periodic=True,
        versions=[
            NewVersion(expected_path, completed, completed, "periodic"),
            NewVersion(wheel_path(current, (0, 1, 1)), completed, now - timedelta(days=10), "manual"),
            NewVersion(wheel_path(current, (0, 1, 0)), completed, now - timedelta(days=11), "periodic"),
            NewVersion(current.name, completed, now - timedelta(days=12), "manual"),
        ],
    )
    mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True)

    result = periodic_update("setuptools", None, for_py_version, current, [], session_app_data, False, os.environ)
    assert result.path == session_app_data.house / expected_path


def test_manual_update_honored(mocker, session_app_data, for_py_version) -> None:
    current = get_embed_wheel("setuptools", for_py_version)
    expected_path = wheel_path(current, (0, 1, 1))
    (session_app_data.house / expected_path).touch()
    now = datetime.now(tz=timezone.utc)
    completed = now
    u_log = UpdateLog(
        started=completed,
        completed=completed,
        periodic=True,
        versions=[
            NewVersion(wheel_path(current, (0, 1, 2)), completed, completed, "periodic"),
            NewVersion(expected_path, completed, now - timedelta(days=10), "manual"),
            NewVersion(wheel_path(current, (0, 1, 0)), completed, now - timedelta(days=11), "periodic"),
            NewVersion(current.name, completed, now - timedelta(days=12), "manual"),
        ],
    )
    mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True)

    result = periodic_update("setuptools", None, for_py_version, current, [], session_app_data, False, os.environ)
    assert result.path == session_app_data.house / expected_path


_UP_NOW: Final[datetime] = datetime.now(tz=timezone.utc)


_UPDATE_SKIP: Final[MappingProxyType[str, UpdateLog]] = MappingProxyType({
    "started_just_now_no_complete": UpdateLog(started=_UP_NOW, completed=None, versions=[], periodic=True),
    "started_1_hour_no_complete": UpdateLog(
        started=_UP_NOW - timedelta(hours=1),
        completed=None,
        versions=[],
        periodic=True,
    ),
    "completed_under_two_weeks": UpdateLog(
        started=None,
        completed=_UP_NOW - timedelta(days=14),
        versions=[],
        periodic=True,
    ),
    "started_just_now_completed_two_weeks": UpdateLog(
        started=_UP_NOW,
        completed=_UP_NOW - timedelta(days=14, seconds=1),
        versions=[],
        periodic=True,
    ),
    "started_1_hour_completed_two_weeks": UpdateLog(
        started=_UP_NOW - timedelta(hours=1),
        completed=_UP_NOW - timedelta(days=14, seconds=1),
        versions=[],
        periodic=True,
    ),
})


@pytest.mark.parametrize("u_log", list(_UPDATE_SKIP.values()), ids=list(_UPDATE_SKIP.keys()))
@pytest.mark.usefixtures("periodic_update_clock")
def test_periodic_update_skip(
    u_log: UpdateLog,
    mocker: MockerFixture,
    for_py_version: str,
    app_data: AppDataDiskFolder,
) -> None:
    app_data.embed_update_log("setuptools", for_py_version).write(u_log.to_dict())
    mocker.patch("virtualenv.seed.wheels.periodic_update.Popen", autospec=True, side_effect=AssertionError)

    assert (
        periodic_update("setuptools", None, for_py_version, None, [], app_data, do_periodic_update=True, env={}),
        app_data.embed_update_log("setuptools", for_py_version).read(),
    ) == (None, u_log.to_dict())


@pytest.fixture
def app_data(tmp_path: Path) -> AppDataDiskFolder:
    return AppDataDiskFolder(str(tmp_path))


@pytest.fixture
def periodic_update_clock(time_freeze: Callable[[datetime], None]) -> None:
    time_freeze(_UP_NOW)


def test_periodic_update_drops_malformed_log(
    malformed_app_data: AppDataDiskFolder,
    for_py_version: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    wheel: Final[Wheel | None] = get_embed_wheel("pip", for_py_version)

    result: Final[Wheel | None] = periodic_update(
        "pip", None, for_py_version, wheel, [], malformed_app_data, False, os.environ
    )

    assert (result, malformed_app_data.embed_update_log("pip", for_py_version).exists(), caplog.messages) == (
        wheel,
        False,
        ["removing malformed embed update log of pip"],
    )


@pytest.mark.parametrize(
    ("pin", "expected"),
    [
        pytest.param(None, "public", id="unpinned"),
        pytest.param("99", "public", id="verified-pin"),
        pytest.param("100", "custom", id="missing-pin"),
    ],
)
def test_offline_private_updates_only_fill_missing_pins(tmp_path: Path, pin: str | None, expected: str) -> None:
    app_data = AppDataDiskFolder(str(tmp_path))
    private = app_data.for_wheel_index({"PIP_INDEX_URL": "https://packages.example/simple"})
    verified_name = "demo-99-py3-none-any.whl"
    (app_data.house / verified_name).write_text("public", encoding="utf-8")
    app_data.embed_update_log("demo", "3.11").write(
        UpdateLog(None, None, [NewVersion(verified_name, _UP_NOW, None, "manual")], False).to_dict()
    )
    digest = hashlib.sha256(b"custom").hexdigest()
    (private.house / digest).mkdir()
    versions = []
    for name in ("demo-100-py3-none-any.whl", verified_name):
        (private.house / digest / name).write_bytes(b"custom")
        versions.append(NewVersion(f"{digest}/{name}", _UP_NOW, None, "manual"))
    private.embed_update_log("demo", "3.11").write(UpdateLog(None, None, versions, False).to_dict())

    wheel = periodic_update("demo", pin, "3.11", None, [], app_data, False, {})
    assert wheel is not None
    assert wheel.path.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize(
    ("filename", "env", "expected"),
    [
        pytest.param("../other/pip-1-py3-none-any.whl", {}, "malformed", id="parent"),
        pytest.param("demo-1-py3-none-any.whl", {}, "malformed", id="wrong-project"),
        pytest.param("pip-1-py3-none-any.whl", {}, "missing", id="missing-file"),
        pytest.param("pip-1-py3-none-any.whl", {"PIP_INDEX_URL": "example"}, "malformed", id="private-flat-name"),
        pytest.param(f"{'0' * 64}/pip-1-py3-none-any.whl", {"PIP_INDEX_URL": "example"}, "changed", id="partial-file"),
    ],
)
def test_cached_wheel_requires_valid_record(
    tmp_path: Path, filename: str, env: dict[str, str], expected: str, caplog: pytest.LogCaptureFixture
) -> None:
    app_data = AppDataDiskFolder(str(tmp_path)).for_wheel_index(env)
    app_data.embed_update_log("pip", "3.11").write(
        UpdateLog(None, None, [NewVersion(filename, _UP_NOW, None, "manual")], False).to_dict()
    )
    partial = app_data.house / ("0" * 64) / "pip-1-py3-none-any.whl"
    partial.parent.mkdir()
    partial.write_bytes(b"partial")

    assert periodic_update("pip", "1", "3.11", None, [], app_data, False, env) is None
    assert expected in caplog.text


def test_periodic_update_auto_update_drops_malformed_log(
    malformed_app_data: AppDataDiskFolder,
    for_py_version: str,
    caplog: pytest.LogCaptureFixture,
    mocker: MockerFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    trigger_update_: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.trigger_update", autospec=True
    )
    wheel: Final[Wheel | None] = get_embed_wheel("pip", for_py_version)

    result: Final[Wheel | None] = periodic_update(
        "pip", None, for_py_version, wheel, [], malformed_app_data, True, os.environ
    )

    log: Final[EmbedDistributionUpdateStoreDisk] = malformed_app_data.embed_update_log("pip", for_py_version)
    # a reset log never completed an update, so handle_auto_update schedules one
    assert (result, trigger_update_.call_count, log.read()["periodic"], caplog.messages) == (
        wheel,
        1,
        True,
        ["removing malformed embed update log of pip"],
    )


def test_add_wheel_to_update_log_drops_malformed_log(
    malformed_app_data: AppDataDiskFolder,
    for_py_version: str,
    caplog: pytest.LogCaptureFixture,
    time_freeze: Callable[[datetime], None],
) -> None:
    caplog.set_level(logging.WARNING)
    time_freeze(_UP_NOW)
    wheel: Final[Wheel] = get_embed_wheel("pip", for_py_version)

    add_wheel_to_update_log(wheel, for_py_version, malformed_app_data)

    assert (malformed_app_data.embed_update_log("pip", for_py_version).read()["versions"], caplog.messages) == (
        [NewVersion(wheel.path.name, _UP_NOW, None, "download").to_dict()],
        ["removing malformed embed update log of pip"],
    )


def test_add_wheel_to_update_log_keeps_one_entry(
    app_data: AppDataDiskFolder, for_py_version: str, caplog: pytest.LogCaptureFixture
) -> None:
    wheel = get_embed_wheel("pip", for_py_version)

    add_wheel_to_update_log(wheel, for_py_version, app_data)
    add_wheel_to_update_log(wheel, for_py_version, app_data)

    versions = app_data.embed_update_log("pip", for_py_version).read()["versions"]
    assert len(versions) == 1
    assert any("already present" in message for message in caplog.messages)


def _start_periodic_update(app_data: AppDataDiskFolder, for_py_version: str) -> None:
    periodic_update("pip", None, for_py_version, None, [], app_data, True, {})


def _finish_periodic_update(app_data: AppDataDiskFolder, for_py_version: str) -> None:
    do_update("pip", for_py_version, None, app_data, [], True, {})


def _record_second_wheel(app_data: AppDataDiskFolder, for_py_version: str) -> None:
    add_wheel_to_update_log(Wheel(Path("pip-2-py3-none-any.whl")), for_py_version, app_data)


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        pytest.param(_start_periodic_update, ["pip-1-py3-none-any.whl"], id="start-update"),
        pytest.param(_finish_periodic_update, ["pip-1-py3-none-any.whl"], id="finish-update"),
        pytest.param(_record_second_wheel, ["pip-1-py3-none-any.whl", "pip-2-py3-none-any.whl"], id="record-wheel"),
    ],
)
def test_update_log_keeps_wheel_recorded_by_another_run(
    app_data: AppDataDiskFolder,
    for_py_version: str,
    mocker: MockerFixture,
    update: Callable[[AppDataDiskFolder, str], None],
    expected: list[str],
) -> None:
    mocker.patch("virtualenv.seed.wheels.periodic_update.trigger_update", autospec=True)
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=None)
    locked, write = JSONStoreDisk.locked, JSONStoreDisk.write
    lock_holders: Final[list[Thread]] = []
    other_run_stopped: Final[Event] = Event()

    def record_wheel() -> None:
        add_wheel_to_update_log(Wheel(Path("pip-1-py3-none-any.whl")), for_py_version, app_data)
        other_run_stopped.set()

    other_run: Final[Thread] = Thread(target=record_wheel, daemon=True)

    @contextmanager
    def track_lock(store: JSONStoreDisk) -> Generator[None, None, None]:
        if lock_holders:
            # the other run has to wait for this one
            other_run_stopped.set()
        with locked(store):
            lock_holders.append(current_thread())
            try:
                yield
            finally:
                lock_holders.clear()

    def write_after_other_run(
        store: JSONStoreDisk, content: dict[str, str | bool | list[dict[str, str | None]] | None]
    ) -> None:
        # between the read and the write, let the other run finish or wait for the lock
        if current_thread() is not other_run:
            other_run.start()
            assert other_run_stopped.wait(30)
        write(store, content)

    mocker.patch.object(JSONStoreDisk, "locked", track_lock)
    mocker.patch.object(JSONStoreDisk, "write", write_after_other_run)

    update(app_data, for_py_version)
    other_run.join(30)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(app_data, "pip", for_py_version).versions
    assert (other_run.is_alive(), sorted(version.filename for version in versions)) == (False, expected)


def _finish_manual_update(app_data: AppDataDiskFolder, for_py_version: str) -> None:
    do_update("pip", for_py_version, None, app_data, [], False, {})


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        pytest.param(
            _start_periodic_update,
            [("pip-4-py3-none-any.whl", "periodic"), ("pip-3-py3-none-any.whl", "download")],
            id="start-update",
        ),
        # a manual update marks the newest periodic entry it read as manual
        pytest.param(
            _finish_manual_update,
            [("pip-4-py3-none-any.whl", "manual"), ("pip-3-py3-none-any.whl", "download")],
            id="finish-update",
        ),
        pytest.param(
            _record_second_wheel,
            [
                ("pip-4-py3-none-any.whl", "periodic"),
                ("pip-3-py3-none-any.whl", "download"),
                ("pip-2-py3-none-any.whl", "download"),
            ],
            id="record-wheel",
        ),
    ],
)
def test_update_log_uses_only_what_it_read_locked(
    app_data: AppDataDiskFolder,
    for_py_version: str,
    mocker: MockerFixture,
    update: Callable[[AppDataDiskFolder, str], None],
    expected: list[tuple[str, str]],
) -> None:
    logged: Final[list[NewVersion]] = [
        NewVersion("pip-4-py3-none-any.whl", _UP_NOW, None, "periodic"),
        NewVersion("pip-3-py3-none-any.whl", _UP_NOW, None, "download"),
    ]
    update_log: Final[JSONStoreDisk] = app_data.embed_update_log("pip", for_py_version)
    update_log.write(UpdateLog(None, None, logged, True).to_dict())
    mocker.patch("virtualenv.seed.wheels.periodic_update.trigger_update", autospec=True)
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=None)
    locked, read = JSONStoreDisk.locked, JSONStoreDisk.read
    held: Final[list[bool]] = []

    @contextmanager
    def track_lock(store: JSONStoreDisk) -> Generator[None, None, None]:
        with locked(store):
            held.append(True)
            try:
                yield
            finally:
                held.clear()

    def read_if_locked(store: JSONStoreDisk) -> dict[str, str | bool | list[dict[str, str | None]] | None] | None:
        # without the lock, Windows may not find the log while another run replaces it
        return read(store) if held else None

    mocker.patch.object(JSONStoreDisk, "locked", track_lock)
    mocker.patch.object(JSONStoreDisk, "read", read_if_locked)

    update(app_data, for_py_version)

    with update_log.locked():
        versions: Final[list[NewVersion]] = UpdateLog.from_app_data(app_data, "pip", for_py_version).versions
    assert [(version.filename, version.source) for version in versions] == expected


@pytest.mark.parametrize(
    ("other_run", "expected"),
    [
        pytest.param(_start_periodic_update, [], id="started-update"),
        pytest.param(_record_second_wheel, ["pip-2-py3-none-any.whl"], id="recorded-wheel"),
    ],
)
def test_periodic_update_follows_change_by_another_run(
    app_data: AppDataDiskFolder,
    for_py_version: str,
    mocker: MockerFixture,
    other_run: Callable[[AppDataDiskFolder, str], None],
    expected: list[str],
) -> None:
    trigger_update_: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.trigger_update", autospec=True
    )
    read = JSONStoreDisk.read

    def read_before_other_run(store: JSONStoreDisk) -> dict[str, str | bool | list[dict[str, str | None]] | None]:
        content = read(store)
        # the other run changes the log once this one has seen that an update is due
        mocker.patch.object(JSONStoreDisk, "read", read)
        other_run(app_data, for_py_version)
        return content

    mocker.patch.object(JSONStoreDisk, "read", read_before_other_run)

    _start_periodic_update(app_data, for_py_version)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(app_data, "pip", for_py_version).versions
    assert (trigger_update_.call_count, [version.filename for version in versions]) == (1, expected)


@pytest.mark.usefixtures("periodic_update_clock")
def test_periodic_update_not_due_needs_no_lock(
    app_data: AppDataDiskFolder, for_py_version: str, mocker: MockerFixture
) -> None:
    app_data.embed_update_log("pip", for_py_version).write(UpdateLog(_UP_NOW, _UP_NOW, [], True).to_dict())
    # a user who may only read the folder cannot create its lock file
    mocker.patch.object(JSONStoreDisk, "locked", autospec=True, side_effect=PermissionError(13, "denied"))
    wheel: Final[Wheel | None] = get_embed_wheel("pip", for_py_version)

    assert periodic_update("pip", None, for_py_version, wheel, [], app_data, True, {}) == wheel


def test_periodic_update_starts_update_without_lock(
    app_data: AppDataDiskFolder, for_py_version: str, mocker: MockerFixture
) -> None:
    # an inline update records its result while this run waits for it
    trigger_update_: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.trigger_update",
        autospec=True,
        side_effect=lambda *_args, **_kwargs: _in_another_run(lambda: _record_second_wheel(app_data, for_py_version)),
    )

    _start_periodic_update(app_data, for_py_version)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(app_data, "pip", for_py_version).versions
    assert (trigger_update_.call_count, [version.filename for version in versions]) == (1, ["pip-2-py3-none-any.whl"])


def _in_another_run(action: Callable[[], None]) -> None:
    # a thread has to wait for the lock like another process, while this one could take it again
    other_run: Final[Thread] = Thread(target=action, daemon=True)
    other_run.start()
    other_run.join(30)
    assert not other_run.is_alive()


@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        pytest.param(
            f"{'b' * 64}/pip-2-py3-none-any.whl",
            [f"{'a' * 64}/pip-1-py3-none-any.whl", f"{'b' * 64}/pip-2-py3-none-any.whl"],
            id="another-wheel",
        ),
        pytest.param(
            f"{'b' * 64}/pip-1-py3-none-any.whl", [f"{'b' * 64}/pip-1-py3-none-any.whl"], id="rebuild-of-logged-wheel"
        ),
    ],
)
def test_do_update_keeps_wheel_recorded_during_download(
    app_data: AppDataDiskFolder, for_py_version: str, mocker: MockerFixture, recorded: str, expected: list[str]
) -> None:
    env: Final[dict[str, str]] = {"PIP_INDEX_URL": "https://packages.example/simple"}
    private: Final[AppData] = app_data.for_wheel_index(env)
    logged: Final[NewVersion] = NewVersion(f"{'a' * 64}/pip-1-py3-none-any.whl", _UP_NOW, None, "periodic")
    private.embed_update_log("pip", for_py_version).write(UpdateLog(None, None, [logged], True).to_dict())
    wheel: Final[Wheel] = Wheel(Path(recorded), cache_name=recorded)
    mocker.patch(
        "virtualenv.seed.wheels.acquire.download_wheel",
        autospec=True,
        side_effect=lambda **_kwargs: _in_another_run(lambda: add_wheel_to_update_log(wheel, for_py_version, private)),
    )

    do_update("pip", for_py_version, None, app_data, [], True, env)

    assert [
        version.filename for version in UpdateLog.from_app_data(private, "pip", for_py_version).versions
    ] == expected


def test_do_update_keeps_wheel_another_update_made_periodic(
    app_data: AppDataDiskFolder, for_py_version: str, mocker: MockerFixture
) -> None:
    pinned: Final[NewVersion] = NewVersion("pip-1-py3-none-any.whl", _UP_NOW, None, "download")
    app_data.embed_update_log("pip", for_py_version).write(UpdateLog(None, None, [pinned], True).to_dict())
    # pip 2 is too new for a periodic update, so that one goes on to pip 1 and logs it as periodic
    mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        autospec=True,
        side_effect=lambda path: _UP_NOW - timedelta(days=1 if path.name.startswith("pip-2") else 30),
    )
    downloads: Final[list[str | None]] = []

    def download(version_spec: str | None, **_kwargs: object) -> Wheel:
        downloads.append(version_spec)
        if len(downloads) == 1:
            # a periodic update starts and finishes while this manual one downloads
            _in_another_run(lambda: _finish_periodic_update(app_data, for_py_version))
        return Wheel(Path("pip-2-py3-none-any.whl" if version_spec is None else "pip-1-py3-none-any.whl"))

    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, side_effect=download)

    _finish_manual_update(app_data, for_py_version)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(app_data, "pip", for_py_version).versions
    assert [version.filename for version in versions] == ["pip-2-py3-none-any.whl", "pip-1-py3-none-any.whl"]


@pytest.mark.parametrize(
    ("logged_app_data", "manual_wheel", "expected"),
    [
        pytest.param([], "pip-2-py3-none-any.whl", [("pip-2-py3-none-any.whl", "manual")], id="new-wheel"),
        pytest.param(
            [NewVersion("pip-2-py3-none-any.whl", _UP_NOW, None, "periodic")],
            "pip-2-py3-none-any.whl",
            [("pip-2-py3-none-any.whl", "manual")],
            id="logged-wheel",
        ),
        pytest.param(
            [],
            "pip-3-py3-none-any.whl",
            [("pip-3-py3-none-any.whl", "manual"), ("pip-2-py3-none-any.whl", "periodic")],
            id="newer-wheel",
        ),
    ],
    indirect=["logged_app_data"],
)
def test_periodic_update_keeps_manual_upgrade_made_meanwhile(
    logged_app_data: AppDataDiskFolder,
    for_py_version: str,
    mocker: MockerFixture,
    manual_wheel: str,
    expected: list[tuple[str, str]],
) -> None:
    mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        autospec=True,
        return_value=_UP_NOW - timedelta(days=30),
    )
    downloads: Final[list[str | None]] = []

    def download(version_spec: str | None, **_kwargs: object) -> Wheel:
        downloads.append(version_spec)
        if len(downloads) > 1:
            return Wheel(Path(manual_wheel))
        # a manual upgrade starts and finishes while this periodic update downloads
        _in_another_run(lambda: _finish_manual_update(logged_app_data, for_py_version))
        return Wheel(Path("pip-2-py3-none-any.whl"))

    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, side_effect=download)

    _finish_periodic_update(logged_app_data, for_py_version)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(logged_app_data, "pip", for_py_version).versions
    assert [(version.filename, version.source) for version in versions] == expected


def test_periodic_update_keeps_manual_upgrade_of_another_build(
    app_data: AppDataDiskFolder, for_py_version: str, mocker: MockerFixture
) -> None:
    env: Final[dict[str, str]] = {"PIP_INDEX_URL": "https://packages.example/simple"}
    mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        autospec=True,
        return_value=_UP_NOW - timedelta(days=30),
    )
    mocker.patch("virtualenv.seed.wheels.periodic_update.yanked_files", autospec=True, return_value=frozenset())
    downloads: Final[list[str | None]] = []

    def download(version_spec: str | None, **_kwargs: object) -> Wheel:
        downloads.append(version_spec)
        # each run gets another build of pip 2 from the custom index
        if len(downloads) > 1:
            return Wheel(Path(f"{'b' * 64}/pip-2-py3-none-any.whl"), cache_name=f"{'b' * 64}/pip-2-py3-none-any.whl")
        # a manual upgrade starts and finishes while this periodic update downloads
        _in_another_run(lambda: do_update("pip", for_py_version, None, app_data, [], False, env))
        return Wheel(Path(f"{'a' * 64}/pip-2-py3-none-any.whl"), cache_name=f"{'a' * 64}/pip-2-py3-none-any.whl")

    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, side_effect=download)

    do_update("pip", for_py_version, None, app_data, [], True, env)

    versions: Final[list[NewVersion]] = UpdateLog.from_app_data(
        app_data.for_wheel_index(env), "pip", for_py_version
    ).versions
    assert [(version.wheel.name, version.source) for version in versions] == [("pip-2-py3-none-any.whl", "manual")]


@pytest.fixture
def logged_app_data(
    request: pytest.FixtureRequest, app_data: AppDataDiskFolder, for_py_version: str
) -> AppDataDiskFolder:
    app_data.embed_update_log("pip", for_py_version).write(UpdateLog(None, None, request.param, True).to_dict())
    return app_data


def test_do_update_drops_malformed_log(
    malformed_app_data: AppDataDiskFolder,
    for_py_version: str,
    caplog: pytest.LogCaptureFixture,
    mocker: MockerFixture,
    time_freeze: Callable[[datetime], None],
) -> None:
    caplog.set_level(logging.WARNING)
    time_freeze(_UP_NOW)
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", return_value=None, autospec=True)

    versions: Final[list[NewVersion] | None] = do_update("pip", for_py_version, None, malformed_app_data, [], True)

    assert (versions, malformed_app_data.embed_update_log("pip", for_py_version).read(), caplog.messages) == (
        [],
        UpdateLog(None, _UP_NOW, [], True).to_dict(),
        ["removing malformed embed update log of pip"],
    )


@pytest.fixture(
    params=[
        pytest.param([1, 2, 3], id="not-a-mapping"),
        pytest.param("oops", id="string"),
        pytest.param({"versions": "abc"}, id="versions-not-a-list"),
        pytest.param({"versions": ["abc"]}, id="version-not-a-mapping"),
        pytest.param({"completed": 5, "started": None, "versions": []}, id="completed-not-a-datetime"),
        pytest.param(
            {
                "versions": [
                    {
                        "filename": "pip-99-py3-none-any.whl",
                        "found_date": None,
                        "release_date": None,
                        "source": "periodic",
                    }
                ]
            },
            id="null-found-date",
        ),
        pytest.param(
            {
                "versions": [
                    {
                        "filename": "pip-99-py3-none-any.whl",
                        "found_date": dump_datetime(_UP_NOW),
                        "release_date": None,
                        "source": [],
                    }
                ]
            },
            id="non-string-source",
        ),
    ]
)
def malformed_app_data(request: pytest.FixtureRequest, tmp_path: Path, for_py_version: str) -> AppDataDiskFolder:
    app_data: Final[AppDataDiskFolder] = AppDataDiskFolder(str(tmp_path))
    app_data.embed_update_log("pip", for_py_version).write(request.param)
    return app_data


_UPDATE_YES: Final[MappingProxyType[str, UpdateLog]] = MappingProxyType({
    "never_started": UpdateLog(started=None, completed=None, versions=[], periodic=False),
    "started_1_hour": UpdateLog(
        started=_UP_NOW - timedelta(hours=1, microseconds=1),
        completed=None,
        versions=[],
        periodic=False,
    ),
    "completed_two_week": UpdateLog(
        started=_UP_NOW - timedelta(days=14, microseconds=2),
        completed=_UP_NOW - timedelta(days=14, microseconds=1),
        versions=[],
        periodic=False,
    ),
})


_DETACHED_KWARGS: Final[dict[str, int | None]] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} | (
    {"creationflags": CREATE_NO_WINDOW} if sys.platform == "win32" else {}
)
_INLINE_KWARGS: Final[dict[str, int | None]] = {"stdout": None, "stderr": None}


@pytest.mark.parametrize("u_log", list(_UPDATE_YES.values()), ids=list(_UPDATE_YES.keys()))
@pytest.mark.usefixtures("periodic_update_clock")
@pytest.mark.parametrize("inline", [pytest.param(False, id="empty-env"), pytest.param(True, id="custom-env")])
def test_periodic_update_trigger(
    u_log: UpdateLog,
    mocker: MockerFixture,
    for_py_version: str,
    app_data: AppDataDiskFolder,
    inline: bool,
) -> None:
    env: Final[dict[str, str]] = {True: {"_VIRTUALENV_PERIODIC_UPDATE_INLINE": "1"}, False: {}}[inline]
    app_data.embed_update_log("setuptools", for_py_version).write(u_log.to_dict())
    process: Final[MockType] = mocker.create_autospec(subprocess.Popen, instance=True, pid=123)
    popen: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.Popen", autospec=True, return_value=process
    )

    assert (
        periodic_update("setuptools", None, for_py_version, None, [], app_data, do_periodic_update=True, env=env),
        app_data.embed_update_log("setuptools", for_py_version).read(),
    ) == (None, UpdateLog(_UP_NOW, u_log.completed, [], True).to_dict())
    assert popen.call_count == 1
    assert popen.call_args.kwargs == {True: _INLINE_KWARGS, False: _DETACHED_KWARGS}[inline] | {
        "env": {**env, "PYTHONSAFEPATH": "1"}
    }
    assert process.communicate.call_count == int(inline)


@pytest.mark.parametrize("zipapp", [pytest.param(False, id="installed"), pytest.param(True, id="zipapp")])
@pytest.mark.parametrize("debug", [pytest.param(False, id="background"), pytest.param(True, id="inline")])
def test_trigger_update_command(
    for_py_version: str, session_app_data: AppDataDiskFolder, mocker: MockerFixture, debug: bool, zipapp: bool
) -> None:
    mocker.patch("virtualenv.seed.wheels.periodic_update.IS_ZIPAPP", zipapp)
    current: Final[Wheel | None] = get_embed_wheel("pip", for_py_version)
    process: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.Popen",
        autospec=True,
    )
    # Python 3.11 rebuilds autospecced children after applying constructor kwargs.
    process.configure_mock(**{"return_value.pid": 123, "return_value.communicate.return_value": (None, None)})
    env: Final[dict[str, str]] = {"_VIRTUALENV_PERIODIC_UPDATE_INLINE": {True: "1", False: "0"}[debug]}
    trigger_update(
        "pip",
        for_py_version,
        current,
        [Path("a"), Path("b")],
        session_app_data,
        env,
        True,
    )
    update: Final[str] = dedent(
        """\
        from virtualenv.report import setup_report, MAX_LEVEL
        from virtualenv.seed.wheels.periodic_update import do_update
        setup_report(MAX_LEVEL, show_pid=True)
        distribution, for_py_version, wheel_path, app_data, periodic, *search_dirs = sys.argv[2:]
        do_update(distribution, for_py_version, wheel_path or None, app_data, search_dirs, periodic == 'True')
        """
    )
    loads: Final[dict[bool, str]] = {
        True: f"import runpy\nwith runpy.run_path(sys.argv[1], run_name='__loader__')['VersionedFindLoad']():\n{indent(update, '    ')}",
        False: dedent(
            """\
            import importlib.util
            spec = importlib.util.spec_from_file_location('virtualenv', sys.argv[1])
            package = importlib.util.module_from_spec(spec)
            sys.modules['virtualenv'] = package
            spec.loader.exec_module(package)
            """
        )
        + update,
    }
    load: Final[str] = loads[zipapp]
    command: Final[str] = f"import sys\nsys.path = [p for p in sys.path if p]\n{load.strip()}"
    process.assert_called_once_with(
        [
            sys.executable,
            "-c",
            command,
            {True: ROOT, False: str(Path(ROOT) / "virtualenv" / "__init__.py")}[zipapp],
            "pip",
            for_py_version,
            str(current.path),
            str(session_app_data),
            "True",
            "a",
            "b",
        ],
        env={**env, "PYTHONSAFEPATH": "1"},
        **{True: _INLINE_KWARGS, False: _DETACHED_KWARGS}[debug],
    )
    assert process.return_value.communicate.call_count == int(debug)


@pytest.fixture
def gb18030_env() -> dict[str, str]:
    env = {**os.environ, "LC_ALL": "zh_CN.gb18030"}
    env.pop("PYTHONUTF8", None)
    env.pop("VIRTUALENV_NO_PERIODIC_UPDATE", None)
    try:
        locale = subprocess.run(["locale", "charmap"], env=env, capture_output=True, encoding="ascii", check=False)
    except OSError:
        pytest.skip("locale command unavailable")
    if locale.returncode != 0 or locale.stdout.strip() != "GB18030":
        pytest.skip("zh_CN.gb18030 locale unavailable")
    return env


@pytest.mark.skipif(
    sys.platform != "linux" or sys.implementation.name != "cpython" or sys.version_info >= (3, 15),
    reason="requires CPython legacy locale decoding",
)
def test_trigger_update_quoted_app_data_in_gb18030(tmp_path: Path, gb18030_env: dict[str, str]) -> None:
    project = tmp_path / "中'\"project"
    project.mkdir()
    run = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "virtualenv", "--app-data", "cache", "--quiet", "env"],
        cwd=project,
        env=gb18030_env
        | {"PIP_NO_INDEX": "1", "_VIRTUALENV_PERIODIC_UPDATE_INLINE": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert (run.returncode, (project / "env/bin/python").is_file(), "CalledProcessError" in run.stderr) == (
        0,
        True,
        True,
    )


def test_do_update_first(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    extra = tmp_path / "extra"
    extra.mkdir()

    pip_version_remote = [
        (wheel_path(wheel, (1, 0, 0)), None),
        (wheel_path(wheel, (0, 1, 0)), _UP_NOW - timedelta(days=1)),
        (wheel_path(wheel, (0, 0, 1)), _UP_NOW - timedelta(days=2)),
        (wheel.path, _UP_NOW - timedelta(days=3)),
        (wheel_path(wheel, (-1, 0, 0)), _UP_NOW - timedelta(days=30)),
    ]
    download_wheels = (Wheel(Path(i[0])) for i in pip_version_remote)

    # the fake takes the same keywords as acquire.download_wheel
    def _download_wheel(  # ruff:ignore[too-many-arguments]
        distribution,
        # the fake takes the same keywords as acquire.download_wheel, this one does not assert on it
        version_spec,  # ruff:ignore[unused-function-argument]
        for_py_version,
        search_dirs,
        app_data,
        to_folder,
        # the fake takes the same keywords as acquire.download_wheel, this one does not assert on it
        env,  # ruff:ignore[unused-function-argument]
    ):
        assert distribution == "pip"
        assert for_py_version == MIN
        assert [str(i) for i in search_dirs] == [str(extra)]
        assert isinstance(app_data, AppDataDiskFolder)
        assert to_folder == app_data_outer.house
        return next(download_wheels)

    download_wheel = mocker.patch(
        "virtualenv.seed.wheels.acquire.download_wheel", side_effect=_download_wheel, autospec=True
    )
    releases = {
        Wheel(Path(wheel)).version: [
            {"upload_time": release_date and datetime.strftime(release_date, "%Y-%m-%dT%H:%M:%S")},
        ]
        for wheel, release_date in pip_version_remote
    }
    pypi_release = json.dumps({"releases": releases})

    @contextmanager
    def _release(url: str, *, timeout: int, context: None) -> Generator[BytesIO, None, None]:
        assert (url, timeout, context) == ("https://pypi.org/pypi/pip/json", 15, None)
        yield BytesIO(pypi_release.encode())

    url_o = mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", side_effect=_release, autospec=True)

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(started=last_update, completed=last_update, versions=[], periodic=True)
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    versions = do_update("pip", MIN, str(pip_version_remote[-1][0]), str(app_data_outer), [str(extra)], True)

    assert download_wheel.call_count == len(pip_version_remote)
    assert url_o.call_count == 1

    expected = [
        NewVersion(Path(wheel).name, _UP_NOW, release and release.replace(microsecond=0), "periodic")
        for wheel, release in pip_version_remote
    ]
    assert versions == expected

    assert read_dict.call_count == 2
    assert write.call_count == 1
    wrote_json = write.call_args[0][1]
    assert wrote_json == {
        "started": dump_datetime(last_update),
        "completed": dump_datetime(_UP_NOW),
        "periodic": True,
        "versions": [e.to_dict() for e in expected],
    }


def test_do_update_skip_already_done(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW + timedelta(hours=1))
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    extra = tmp_path / "extra"
    extra.mkdir()

    def _download_wheel(**_kwargs):
        return wheel

    download_wheel = mocker.patch(
        "virtualenv.seed.wheels.acquire.download_wheel", side_effect=_download_wheel, autospec=True
    )
    url_o = mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", side_effect=RuntimeError, autospec=True)

    released = _UP_NOW - timedelta(days=30)
    u_log = UpdateLog(
        started=_UP_NOW - timedelta(days=31),
        completed=released,
        versions=[NewVersion(filename=wheel.path.name, found_date=released, release_date=released, source="periodic")],
        periodic=True,
    )
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    versions = do_update("pip", MIN, str(wheel.path), str(app_data_outer), [str(extra)], False)

    assert download_wheel.call_count == 1
    assert read_dict.call_count == 2
    assert not url_o.call_count
    assert versions == []

    assert write.call_count == 1
    wrote_json = write.call_args[0][1]
    assert wrote_json == {
        "started": dump_datetime(_UP_NOW + timedelta(hours=1)),
        "completed": dump_datetime(_UP_NOW + timedelta(hours=1)),
        "periodic": False,
        "versions": [
            {
                "filename": wheel.path.name,
                "release_date": dump_datetime(released),
                "found_date": dump_datetime(released),
                "source": "manual",  # changed from "periodic" to "manual"
            },
        ],
    }


def test_new_version_eq() -> None:
    now = datetime.now(tz=timezone.utc)
    value = NewVersion("a", now, now, "periodic")
    assert value == NewVersion("a", now, now, "periodic")


def test_new_version_ne() -> None:
    assert NewVersion("a", datetime.now(tz=timezone.utc), datetime.now(tz=timezone.utc), "periodic") != NewVersion(
        "a",
        datetime.now(tz=timezone.utc),
        datetime.now(tz=timezone.utc) + timedelta(hours=1),
        "manual",
    )


def test_get_release_unsecure(mocker, caplog, monkeypatch) -> None:
    monkeypatch.setenv("VIRTUALENV_PERIODIC_UPDATE_INSECURE", "1")

    @contextmanager
    def _release(url: str, *, timeout: int, context: SSLContext | None) -> Generator[BytesIO, None, None]:
        assert (url, timeout) == ("https://pypi.org/pypi/pip/json", 15)
        if context is None:
            msg = "insecure"
            raise URLError(msg)
        assert context
        yield BytesIO(json.dumps({"releases": {"20.1": [{"upload_time": "2020-12-22T12:12:12"}]}}).encode())

    url_o = mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", side_effect=_release, autospec=True)

    result = release_date_for_wheel_path(Path("pip-20.1.whl"))

    assert result == datetime(year=2020, month=12, day=22, hour=12, minute=12, second=12, tzinfo=timezone.utc)
    assert url_o.call_count == 2
    assert "insecure" in caplog.text
    assert " failed " in caplog.text


@pytest.mark.parametrize("stall", ["headers", "redirect-body", "body"])
def test_pypi_metadata_request_deadline(stall: str, mocker: MockerFixture, caplog: pytest.LogCaptureFixture) -> None:
    release, finished = Event(), Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if stall == "headers":
                release.wait(5)
            if self.path == "/redirect" and stall == "redirect-body":
                self.send_response(302)
                self.send_header("Location", "/metadata")
                self.end_headers()
                release.wait(5)
                return
            self.send_response(200)
            self.end_headers()
            if stall == "body":
                release.wait(5)
            self.wfile.write(b'{"releases":{"20.1":[{"upload_time":"2020-12-22T12:12:12"}]}}')

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        @contextmanager
        def local_response(
            _url: str, *, timeout: int, context: SSLContext | None
        ) -> Generator[HTTPResponse, None, None]:
            assert context is None
            try:
                with build_opener(ProxyHandler({})).open(
                    f"http://127.0.0.1:{server.server_port}/redirect", timeout=timeout
                ) as response:
                    yield response
            finally:
                finished.set()

        mocker.patch("virtualenv.seed.wheels.periodic_update._PYPI_DEADLINE", 0.1)
        mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", autospec=True, side_effect=local_response)
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        try:
            assert release_date_for_wheel_path(Path("pip-20.1.whl")) is None
            assert "timed out waiting 0.1 seconds for https://pypi.org/pypi/pip/json" in caplog.text
        finally:
            release.set()
            try:
                assert finished.wait(5)
            finally:
                server.shutdown()


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="zero"),
        pytest.param("false", id="false"),
        pytest.param("no", id="no"),
        pytest.param("off", id="off"),
        pytest.param("FALSE", id="uppercase-false"),
        pytest.param("OFF", id="uppercase-off"),
        pytest.param("", id="empty"),
        pytest.param("invalid", id="invalid"),
    ],
)
def test_false_update_option_keeps_certificate_verification(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, value: str
) -> None:
    monkeypatch.setenv("VIRTUALENV_PERIODIC_UPDATE_INSECURE", value)
    _assert_release_lookup_verifies_certificate(mocker)


def _assert_release_lookup_verifies_certificate(mocker: MockerFixture) -> None:
    request: Final[MockType] = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen", autospec=True, side_effect=URLError("certificate failure")
    )
    assert release_date_for_wheel_path(Path("pip-20.1.whl")) is None
    assert request.call_args_list == [mocker.call("https://pypi.org/pypi/pip/json", timeout=15, context=None)]


def test_unset_update_option_keeps_certificate_verification(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    monkeypatch.delenv("VIRTUALENV_PERIODIC_UPDATE_INSECURE", raising=False)
    _assert_release_lookup_verifies_certificate(mocker)


def test_get_release_fails(mocker, caplog) -> None:
    exc = RuntimeError("oh no")
    url_o = mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", side_effect=exc, autospec=True)

    result = release_date_for_wheel_path(Path("pip-20.1.whl"))

    assert result is None
    assert url_o.call_count == 1
    assert repr(exc) in caplog.text


def test_verify_wheel_digest_matches(tmp_path, mocker) -> None:
    wheel = Wheel(tmp_path / "pip-20.1-py3-none-any.whl")
    wheel.path.write_bytes(b"content")
    _pypi_release_response(mocker, wheel.name, {"sha256": hashlib.sha256(b"content").hexdigest()})

    verify_wheel_digest(wheel)  # must not raise


def _pypi_release_response(mocker, filename, digests, version="20.1"):
    body = json.dumps({"releases": {version: [{"filename": filename, "digests": digests}]}})
    return mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen", return_value=BytesIO(body.encode()), autospec=True
    )


def test_verify_wheel_digest_mismatch(tmp_path, mocker) -> None:
    wheel = Wheel(tmp_path / "pip-20.1-py3-none-any.whl")
    wheel.path.write_bytes(b"content")
    _pypi_release_response(mocker, wheel.name, {"sha256": "0" * 64})

    with pytest.raises(RuntimeError, match=r"has sha256 .* but PyPI reports"):
        verify_wheel_digest(wheel)


@pytest.mark.parametrize(
    ("filename", "digests", "version"),
    [
        pytest.param("setuptools-99.0-py3-none-any.whl", {"sha256": "0" * 64}, "20.1", id="filename_not_in_release"),
        pytest.param(
            "pip-20.1-py3-none-any.whl", {"md5": "d41d8cd98f00b204e9800998ecf8427e"}, "20.1", id="no_sha256_digest"
        ),
        pytest.param("pip-20.1-py3-none-any.whl", {"sha256": "0" * 64}, "19.0", id="version_not_in_releases"),
    ],
)
@pytest.mark.usefixtures("retry_sleep")
def test_verify_wheel_digest_rejects_when_unverifiable(tmp_path, mocker, filename, digests, version) -> None:
    wheel = Wheel(tmp_path / "pip-20.1-py3-none-any.whl")
    wheel.path.write_bytes(b"content")
    _pypi_release_response(mocker, filename, digests, version)

    with pytest.raises(UnverifiedWheelError, match=r"could not obtain its sha256 from PyPI"):
        verify_wheel_digest(wheel)


def test_verify_wheel_digest_rejects_after_retrying_pypi_lookup(tmp_path, mocker, retry_sleep) -> None:
    wheel = Wheel(tmp_path / "pip-20.1-py3-none-any.whl")
    wheel.path.write_bytes(b"content")
    mocker.patch("virtualenv.seed.wheels.periodic_update.urlopen", side_effect=URLError("offline"), autospec=True)

    with pytest.raises(UnverifiedWheelError, match=r"could not obtain its sha256 from PyPI"):
        verify_wheel_digest(wheel)

    assert [entry.args for entry in retry_sleep.call_args_list] == [(1.0,), (2.0,), (4.0,)]


@pytest.mark.usefixtures("retry_sleep")
def test_verify_wheel_digest_recovers_on_retry(tmp_path, mocker) -> None:
    wheel = Wheel(tmp_path / "pip-20.1-py3-none-any.whl")
    wheel.path.write_bytes(b"content")
    body = json.dumps({"releases": {"20.1": [{"filename": wheel.name, "digests": {"sha256": "0" * 64}}]}})
    mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen",
        side_effect=[URLError("offline"), BytesIO(body.encode())],
        autospec=True,
    )

    with pytest.raises(RuntimeError, match=r"has sha256 .* but PyPI reports 0{64}"):
        verify_wheel_digest(wheel)


def test_download_stop_with_embed(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    pip_version_remote = [wheel_path(wheel, (0, 0, 2)), wheel_path(wheel, (0, 0, 1)), wheel_path(wheel, (-1, 0, 0))]

    download_wheel = mock_download(mocker, pip_version_remote)
    url_o = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen", side_effect=URLError("unavailable"), autospec=True
    )

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(started=last_update, completed=last_update, versions=[], periodic=True)
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    do_update("pip", MIN, str(wheel.path), str(app_data_outer), [], True)

    assert download_wheel.call_count == 3
    assert url_o.call_count == 1

    assert read_dict.call_count == 2
    assert write.call_count == 1


def mock_download(mocker, pip_version_remote):
    def download():
        index = 0
        while True:
            path = pip_version_remote[index]
            index += 1
            yield Wheel(Path(path))

    do = download()
    return mocker.patch(
        "virtualenv.seed.wheels.acquire.download_wheel",
        side_effect=lambda *_a, **_k: next(do),
        autospec=True,
    )


def test_download_manual_stop_after_one_download(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))

    download_wheel = mock_download(mocker, [wheel_path(wheel, (0, 1, 1))])
    url_o = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen", side_effect=URLError("unavailable"), autospec=True
    )

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(started=last_update, completed=last_update, versions=[], periodic=True)
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    do_update("pip", MIN, str(wheel.path), str(app_data_outer), [], False)

    assert download_wheel.call_count == 1
    assert url_o.call_count == 1
    assert read_dict.call_count == 2
    assert write.call_count == 1


def test_download_manual_ignores_pre_release(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    pip_version_remote = [wheel_path(wheel, (0, 0, 1))]
    pip_version_pre = NewVersion(Path(wheel_path(wheel, (0, 1, 0), "b1")).name, _UP_NOW, None, "downloaded")

    download_wheel = mock_download(mocker, pip_version_remote)
    url_o = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.urlopen", side_effect=URLError("unavailable"), autospec=True
    )

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(started=last_update, completed=last_update, versions=[pip_version_pre], periodic=True)
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    do_update("pip", MIN, str(wheel.path), str(app_data_outer), [], False)

    assert download_wheel.call_count == 1
    assert url_o.call_count == 1
    assert read_dict.call_count == 2
    assert write.call_count == 1
    wrote_json = write.call_args[0][1]
    assert wrote_json["versions"] == [
        {
            "filename": Path(pip_version_remote[0]).name,
            "release_date": None,
            "found_date": dump_datetime(_UP_NOW),
            "source": "manual",
        },
        pip_version_pre.to_dict(),
    ]


def test_download_periodic_stop_at_first_usable(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    pip_version_remote = [wheel_path(wheel, (0, 1, 1)), wheel_path(wheel, (0, 1, 0))]
    rel_date_remote = [_UP_NOW - timedelta(days=1), _UP_NOW - timedelta(days=30)]

    download_wheel = mock_download(mocker, pip_version_remote)

    rel_date_gen = iter(rel_date_remote)
    release_date = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        side_effect=lambda *_a, **_k: next(rel_date_gen),
        autospec=True,
    )

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(started=last_update, completed=last_update, versions=[], periodic=True)
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    do_update("pip", MIN, str(wheel.path), str(app_data_outer), [], True)

    assert download_wheel.call_count == 2
    assert release_date.call_count == 2
    assert read_dict.call_count == 2
    assert write.call_count == 1


def test_download_periodic_stop_at_first_usable_with_previous_minor(tmp_path, mocker, time_freeze) -> None:
    time_freeze(_UP_NOW)
    wheel = get_embed_wheel("pip", MIN)
    app_data_outer = AppDataDiskFolder(str(tmp_path / "app"))
    pip_version_remote = [wheel_path(wheel, (0, 1, 1)), wheel_path(wheel, (0, 1, 0)), wheel_path(wheel, (-1,))]
    rel_date_remote = [_UP_NOW - timedelta(days=1), _UP_NOW - timedelta(days=30), _UP_NOW - timedelta(days=40)]
    downloaded_versions = [
        NewVersion(Path(pip_version_remote[2]).name, rel_date_remote[2], None, "download"),
        NewVersion(Path(pip_version_remote[0]).name, rel_date_remote[0], None, "download"),
    ]

    download_wheel = mock_download(mocker, pip_version_remote)

    rel_date_gen = iter(rel_date_remote)
    release_date = mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        side_effect=lambda *_a, **_k: next(rel_date_gen),
        autospec=True,
    )

    last_update = _UP_NOW - timedelta(days=14)
    u_log = UpdateLog(
        started=last_update,
        completed=last_update,
        versions=downloaded_versions,
        periodic=True,
    )
    read_dict = mocker.patch(
        "virtualenv.app_data.via_disk_folder.JSONStoreDisk.read", return_value=u_log.to_dict(), autospec=True
    )
    write = mocker.patch("virtualenv.app_data.via_disk_folder.JSONStoreDisk.write", autospec=True)

    do_update("pip", MIN, str(wheel.path), str(app_data_outer), [], True)

    assert download_wheel.call_count == 2
    assert release_date.call_count == 2
    assert read_dict.call_count == 2
    assert write.call_count == 1
    wrote_json = write.call_args[0][1]
    assert wrote_json["versions"] == [
        {
            "filename": Path(pip_version_remote[0]).name,
            "release_date": dump_datetime(rel_date_remote[0]),
            "found_date": dump_datetime(_UP_NOW),
            "source": "periodic",
        },
        {
            "filename": Path(pip_version_remote[1]).name,
            "release_date": dump_datetime(rel_date_remote[1]),
            "found_date": dump_datetime(_UP_NOW),
            "source": "periodic",
        },
        downloaded_versions[0].to_dict(),
    ]


def test_update_uses_selected_installation_and_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root: Final[Path] = tmp_path / "vendored"
    package: Final[Path] = root / "virtualenv"
    copytree(Path(ROOT) / "virtualenv", package, ignore=ignore_patterns("__pycache__"))
    version: Final[Path] = package / "version.py"
    version.write_text('__version__ = "99.0.0"\n', encoding="utf-8")
    entry: Final[Path] = package / "__init__.py"
    entry.write_text(
        f"{entry.read_text(encoding='utf-8')}\nprint(__version__)\n"
        "print(__import__('os').environ['VIRTUALENV_ENV_PROBE'])\n"
        "print('safe_path:', getattr(__import__('sys').flags, 'safe_path', False))\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("virtualenv.seed.wheels.periodic_update.ROOT", str(root))
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("VIRTUALENV_ENV_PROBE", "parent")
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    trigger_update(
        "pip",
        f"{sys.version_info.major}.{sys.version_info.minor}",
        None,
        [],
        AppDataDiskFolder(str(tmp_path / "data")),
        {**os.environ, "_VIRTUALENV_PERIODIC_UPDATE_INLINE": "1", "VIRTUALENV_ENV_PROBE": "supplied"},
        True,
    )
    expected = {"99.0.0", "supplied", f"safe_path: {hasattr(sys.flags, 'safe_path')}"}
    assert expected <= set(capfd.readouterr().out.splitlines())


@pytest.mark.parametrize(
    ("logged", "yanked", "kept"),
    [
        pytest.param([(0, 2), (0, 1, 1)], [(0, 2)], [(0, 1, 2), (0, 1, 1)], id="yanked-on-top"),
        pytest.param([(0, 1, 2), (0, 2), (0, 1, 1)], [(0, 2)], [(0, 1, 2), (0, 1, 1)], id="replacement-on-top"),
        pytest.param([(0, 2), (0, 1, 1)], [], [(0, 1, 2), (0, 2), (0, 1, 1)], id="not-yanked"),
        pytest.param([(0, 2), (0, 1, 1)], None, [(0, 1, 2), (0, 2), (0, 1, 1)], id="index-unreadable"),
    ],
)
def test_do_update_drops_yanked_versions(  # ruff:ignore[too-many-arguments]  # fixtures plus the three parameters
    app_data: AppDataDiskFolder,
    mocker: MockerFixture,
    time_freeze: Callable[[datetime], None],
    logged: list[tuple[int, ...]],
    yanked: list[tuple[int, ...]] | None,
    kept: list[tuple[int, ...]],
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(
            released,
            released,
            [NewVersion(Path(wheel_path(current, bump)).name, released, released, "periodic") for bump in logged],
            True,
        ).to_dict()
    )
    replacement: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 2))))
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=replacement)
    _fake_index(mocker, _wheel_names(current, yanked), {})
    time_freeze(_UP_NOW)

    do_update("pip", MIN, None, str(app_data), [], True)

    assert [v.filename for v in UpdateLog.from_app_data(app_data, "pip", MIN).versions] == [
        Path(wheel_path(current, bump)).name for bump in kept
    ]


def _fake_index(mocker: MockerFixture, yanked: set[str] | None, released: dict[str, datetime]) -> MockType:
    default: Final[datetime] = _UP_NOW - timedelta(days=40)
    mocker.patch(
        "virtualenv.seed.wheels.periodic_update.release_date_for_wheel_path",
        autospec=True,
        side_effect=lambda path: released.get(path.name, default),
    )
    return mocker.patch(
        "virtualenv.seed.wheels.periodic_update.yanked_files",
        autospec=True,
        return_value=None if yanked is None else frozenset(yanked),
    )


def _wheel_names(current: Wheel, bumps: list[tuple[int, ...]] | None) -> set[str] | None:
    return None if bumps is None else {Path(wheel_path(current, bump)).name for bump in bumps}


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(PermissionError(13, "denied"), id="os-error"),
        pytest.param(ValueError("bad page"), id="value-error"),
        pytest.param(LookupError("unknown codec"), id="lookup-error"),
        pytest.param(RuntimeError("no home"), id="runtime-error"),
        pytest.param(HTTPException("bad status"), id="http-exception"),
        pytest.param(configparser.Error("bad config"), id="config-error"),
    ],
)
def test_do_update_keeps_logged_versions_when_yank_check_raises(
    app_data: AppDataDiskFolder,
    mocker: MockerFixture,
    time_freeze: Callable[[datetime], None],
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    logged: Final[list[str]] = [Path(wheel_path(current, bump)).name for bump in [(0, 2), (0, 1, 1)]]
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(
            released, released, [NewVersion(name, released, released, "periodic") for name in logged], True
        ).to_dict()
    )
    replacement: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 2))))
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=replacement)
    _fake_index(mocker, None, {}).side_effect = error
    time_freeze(_UP_NOW)
    caplog.set_level(logging.WARNING)

    do_update("pip", MIN, None, str(app_data), [], True)

    assert [v.filename for v in UpdateLog.from_app_data(app_data, "pip", MIN).versions] == [
        replacement.name,
        *logged,
    ]
    assert f"could not check pip for yanked releases, keeping them: {error!r}" in caplog.text


def test_periodic_update_seeds_replacement_of_yanked(
    app_data: AppDataDiskFolder, mocker: MockerFixture, time_freeze: Callable[[datetime], None]
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    replacement: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 2))))
    yanked: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 2))))
    (app_data.house / replacement.name).touch()
    # the day-old replacement is usable only once no yanked entry sits between it and its minor's older patch
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(
            released,
            released,
            [
                NewVersion(replacement.name, released, _UP_NOW - timedelta(days=1), "periodic"),
                NewVersion(yanked.name, released, released, "periodic"),
                NewVersion(Path(wheel_path(current, (0, 1, 1))).name, released, released, "periodic"),
            ],
            True,
        ).to_dict()
    )
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=replacement)
    _fake_index(mocker, {yanked.name}, {})
    time_freeze(_UP_NOW)
    do_update("pip", MIN, None, str(app_data), [], True)

    result: Final[Wheel | None] = periodic_update("pip", None, MIN, current, [], app_data, False, {})

    assert result is not None
    assert result.name == replacement.name


def test_do_update_drops_yanked_patch_below_newest(
    app_data: AppDataDiskFolder, mocker: MockerFixture, time_freeze: Callable[[datetime], None]
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    yanked: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 2))))
    newer_minor: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 2))))
    older_patch: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 1))))
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(released, released, [NewVersion(yanked.name, released, released, "periodic")], True).to_dict()
    )
    # pip offers the new minor, still in its grace period, then skips the yanked patch for the one below it
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, side_effect=[newer_minor, older_patch])
    _fake_index(mocker, {yanked.name}, {newer_minor.name: _UP_NOW - timedelta(days=1)})
    time_freeze(_UP_NOW)

    do_update("pip", MIN, None, str(app_data), [], True)

    assert [v.filename for v in UpdateLog.from_app_data(app_data, "pip", MIN).versions] == [
        newer_minor.name,
        older_patch.name,
    ]


def test_do_update_keeps_yanked_at_or_below_bundle(
    app_data: AppDataDiskFolder, mocker: MockerFixture, time_freeze: Callable[[datetime], None]
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    below: Final[Wheel] = Wheel(Path(wheel_path(current, (-1,))))
    replacement: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1, 2))))
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(released, released, [NewVersion(below.name, released, released, "periodic")], True).to_dict()
    )
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=replacement)
    # the bundled wheel beats a release at or below it, yanked or not
    index: Final[MockType] = _fake_index(mocker, {below.name}, {})
    time_freeze(_UP_NOW)

    do_update("pip", MIN, str(current.path), str(app_data), [], True)

    assert [v.filename for v in UpdateLog.from_app_data(app_data, "pip", MIN).versions] == [
        replacement.name,
        below.name,
    ]
    index.assert_not_called()


def test_do_update_finding_nothing_new_skips_yank_check(
    app_data: AppDataDiskFolder, mocker: MockerFixture, time_freeze: Callable[[datetime], None]
) -> None:
    current: Final[Wheel | None] = get_embed_wheel("pip", MIN)
    assert current is not None
    released: Final[datetime] = _UP_NOW - timedelta(days=40)
    logged: Final[Wheel] = Wheel(Path(wheel_path(current, (0, 1))))
    app_data.embed_update_log("pip", MIN).write(
        UpdateLog(released, released, [NewVersion(logged.name, released, released, "periodic")], True).to_dict()
    )
    mocker.patch("virtualenv.seed.wheels.acquire.download_wheel", autospec=True, return_value=logged)
    # the index would report it yanked, but an update that finds nothing new does not ask
    index: Final[MockType] = _fake_index(mocker, {logged.name}, {})
    time_freeze(_UP_NOW)

    do_update("pip", MIN, str(current.path), str(app_data), [], True)

    assert [v.filename for v in UpdateLog.from_app_data(app_data, "pip", MIN).versions] == [logged.name]
    index.assert_not_called()


def test_new_version_equality_and_not_implemented() -> None:
    from unittest.mock import ANY  # ruff:ignore[import-outside-top-level]  # used only in this test

    class SubNewVersion(NewVersion):
        pass

    version = NewVersion("pip-1.0-py3-none-any.whl", _UP_NOW, None, "manual")
    assert version == NewVersion("pip-1.0-py3-none-any.whl", _UP_NOW, None, "manual")
    assert version != NewVersion("pip-2.0-py3-none-any.whl", _UP_NOW, None, "manual")
    assert version != SubNewVersion("pip-1.0-py3-none-any.whl", _UP_NOW, None, "manual")
    assert type(version).__eq__(version, "other") is NotImplemented  # ruff:ignore[unnecessary-dunder-call]  # checks protocol
    assert type(version).__ne__(version, "other") is NotImplemented  # ruff:ignore[unnecessary-dunder-call]  # checks protocol
    assert version == ANY
    assert (version != ANY) is False

    class Comparator:  # ruff:ignore[eq-without-hash]  # unhashed test double
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __eq__(self, other: object) -> bool:
            self.calls.append("eq")
            return other is version

        def __ne__(self, other: object) -> bool:
            self.calls.append("ne")
            return other is version

    comparator = Comparator()
    assert (version == comparator) is True
    assert (version != comparator) is True
    assert comparator.calls == ["eq", "ne"]
