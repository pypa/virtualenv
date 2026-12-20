from __future__ import annotations

import os
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from virtualenv.app_data import AppDataDiskFolder
from virtualenv.run import cli_run, session_via_cli
from virtualenv.seed.wheels.bundle import from_bundle
from virtualenv.seed.wheels.embed import MAX, MIN, get_embed_wheel
from virtualenv.seed.wheels.periodic_update import NewVersion, UpdateLog
from virtualenv.seed.wheels.util import Version, Wheel, discover_wheels, python_series, python_version

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("26.3", "26.3", id="canonical"),
        pytest.param("v26.3", "26.3", id="v-prefix"),
        pytest.param(" 26.3\r", "26.3", id="whitespace"),
        pytest.param("26.3RC1", "26.3rc1", id="case"),
        pytest.param("26.3.0", "26.3.0", id="trailing-zero-kept"),
        pytest.param("bundle", "bundle", id="bundle"),
        pytest.param(" none\r", "none", id="keyword-whitespace"),
    ],
)
def test_validate_normalizes_version(value: str, expected: str) -> None:
    assert Version.validate(value) == expected


@pytest.mark.parametrize(
    "distribution",
    [pytest.param("pip", id="pip"), pytest.param("setuptools", id="setuptools")],
)
def test_embed_wheel_below_oldest_supported_is_missing(distribution: str) -> None:
    assert get_embed_wheel(distribution, "3.9") is None


def test_embed_wheel_oldest_supported_is_present() -> None:
    assert get_embed_wheel("pip", MIN) is not None


def test_embed_wheel_future_version_reuses_newest() -> None:
    assert str(get_embed_wheel("pip", "3.99")) == str(get_embed_wheel("pip", MAX))


def test_embed_wheel_full_version_uses_series() -> None:
    series = "3.13"
    full = get_embed_wheel("pip", f"{series}.7")
    release = get_embed_wheel("pip", series)
    assert full is not None
    assert release is not None
    assert full.path == release.path


@pytest.mark.parametrize(
    ("version_info", "expected"),
    [
        pytest.param((3, 12, 1, "final", 0), "3.12.1", id="final"),
        pytest.param((3, 14, 0, "candidate", 1), "3.14.0rc1", id="candidate"),
        pytest.param((3, 14, 0, "alpha", 2), "3.14.0a2", id="alpha"),
        pytest.param((3, 14, 0, "beta", 3), "3.14.0b3", id="beta"),
    ],
)
def test_python_version_keeps_patch_and_prerelease(version_info: tuple[int, int, int, str, int], expected: str) -> None:
    assert python_version(version_info) == expected


def test_python_version_matches_this_interpreter() -> None:
    expected = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info.releaselevel != "final":
        suffix = {"alpha": "a", "beta": "b", "candidate": "rc"}[sys.version_info.releaselevel]
        expected = f"{expected}{suffix}{sys.version_info.serial}"
    assert python_version(sys.version_info) == expected
    assert python_series(expected) == f"{sys.version_info.major}.{sys.version_info.minor}"


def test_bad_as_version_tuple() -> None:
    with pytest.raises(ValueError, match="bad"):
        Wheel.as_version_tuple("bad")


def test_wheel_not_support() -> None:
    assert get_embed_wheel("setuptools", MAX).support_py("3.3") is False


def test_wheel_repr() -> None:
    wheel = get_embed_wheel("setuptools", MAX)
    assert str(wheel.path) in repr(wheel)


def test_unknown_distribution() -> None:
    assert get_embed_wheel("unknown", MAX) is None


@pytest.mark.parametrize(
    ("requires", "py_version", "expected"),
    [
        pytest.param("~=3.9", "3.9", True, id="compatible-release-same-minor"),
        pytest.param("~=3.9", "3.14", True, id="compatible-release-later-minor"),
        pytest.param("~=3.9", "4.0", False, id="compatible-release-next-major"),
        pytest.param(">=3.10,!=3.11.*", "3.11", False, id="every-clause-must-hold"),
        pytest.param(">=3.10,!=3.11.*", "3.12", True, id="every-clause-holds"),
        pytest.param(">= 3.9 , != 3.10.*", "3.12", True, id="whitespace"),
        pytest.param(">=3.6.*", "3.9", False, id="invalid-specifier-skipped"),
        pytest.param("foo", "3.9", False, id="garbage-skipped"),
        # major.minor is compared as micro 0
        pytest.param(">=3.12.1", "3.12", False, id="patch-floor-against-series"),
        pytest.param(">=3.12.1", "3.12.1", True, id="patch-floor-met"),
        pytest.param("<3.12.1", "3.12", True, id="patch-ceiling-against-series"),
        pytest.param("<3.12.1", "3.12.7", False, id="patch-ceiling-passed"),
        pytest.param(">=3.14", "3.14.0rc1", False, id="final-floor-rejects-candidate"),
        pytest.param(">=3.13", "3.14.0rc1", True, id="earlier-floor-admits-candidate"),
    ],
)
def test_support_py(pip_wheel: Callable[[str, str], Wheel], requires: str, py_version: str, expected: bool) -> None:
    assert pip_wheel(f"Requires-Python: {requires}\n", "1.0").support_py(py_version) is expected


@pytest.mark.parametrize(
    ("headers", "py_version", "expected"),
    [
        pytest.param("", "3.9", True, id="no-header"),
        pytest.param("requires-python: >=3.12\n", "3.9", False, id="lowercase-header"),
        pytest.param("Requires-Python: >=3.9,\n <3.10\n", "3.12", False, id="folded-header"),
        pytest.param("\nRequires-Python: >=3.99\n", "3.9", True, id="body-only"),
    ],
)
def test_support_py_reads_header(
    pip_wheel: Callable[[str, str], Wheel], headers: str, py_version: str, expected: bool
) -> None:
    assert pip_wheel(headers, "1.0").support_py(py_version) is expected


@pytest.mark.parametrize(
    ("requires", "py_version", "expected"),
    [
        pytest.param(">=3.12.1", "3.12", [], id="series-looks-like-micro-zero"),
        pytest.param(">=3.12.1", "3.12.7", ["99"], id="patch-satisfies-floor"),
        pytest.param("<3.12.1", "3.12.7", [], id="patch-passes-ceiling"),
        pytest.param("<3.12.1", "3.12.0", ["99"], id="exact-micro-under-ceiling"),
    ],
)
def test_discover_wheels_honors_patch_requires_python(
    tmp_path: Path, pip_wheel: Callable[[str, str], Wheel], requires: str, py_version: str, expected: list[str]
) -> None:
    pip_wheel(f"Requires-Python: {requires}\n", "99")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, py_version)] == expected


def test_seeders_pass_full_python_version(tmp_path: Path, mocker: pytest.MockerFixture) -> None:
    seen: list[dict[str, str]] = []

    def spy(**kwargs: str) -> None:
        seen.append(kwargs)

    mocker.patch("virtualenv.seed.embed.via_app_data.via_app_data.get_wheel", side_effect=spy, autospec=True)
    with pytest.raises(RuntimeError, match="seed failed"):
        cli_run([
            str(tmp_path / "app-data"),
            "--pip",
            "embed",
            "--no-setuptools",
            "--no-periodic-update",
            "--no-download",
        ])

    session = session_via_cli([
        str(tmp_path / "pip-invoke"),
        "--seeder",
        "pip",
        "--pip",
        "embed",
        "--no-setuptools",
        "--no-periodic-update",
        "--no-download",
    ])
    session.creator.run()
    mocker.patch("virtualenv.seed.embed.pip_invoke.get_wheel", side_effect=spy, autospec=True)
    with pytest.raises(RuntimeError, match="could not get wheel"):
        session.seeder.run(session.creator)

    series = f"{sys.version_info.major}.{sys.version_info.minor}"
    full = python_version(sys.version_info)
    assert seen
    assert {(call["for_py_version"], call["compatible_version"]) for call in seen} == {(series, full)}


def test_extra_search_dir_uses_full_python_version(tmp_path: Path, pip_wheel: Callable[[str, str], Wheel]) -> None:
    pip_wheel("Requires-Python: >=3.12.1\n", "99")
    app_data = AppDataDiskFolder(str(tmp_path / "app"))
    # do not start a background update; this only checks which wheel the search directory contributes
    matched = from_bundle("pip", None, "3.12", [tmp_path], app_data, False, os.environ, compatible_version="3.12.7")
    rejected = from_bundle("pip", None, "3.12", [tmp_path], app_data, False, os.environ, compatible_version="3.12.0")

    assert matched is not None
    assert matched.version == "99"
    assert rejected is not None
    assert rejected.version != "99"


def test_cached_update_honors_patch_requires_python(tmp_path: Path) -> None:
    series = f"{sys.version_info.major}.{sys.version_info.minor}"
    bundled = get_embed_wheel("pip", series)
    assert bundled is not None
    newer = f"{int(bundled.version.split('.')[0]) + 1}.0"
    app_data = AppDataDiskFolder(str(tmp_path / "app"))
    name = f"pip-{newer}-py3-none-any.whl"
    requires = f">={series}.{sys.version_info.micro + 1}"
    with zipfile.ZipFile(app_data.house / name, "w") as zip_file:
        zip_file.writestr(
            f"pip-{newer}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: pip\nVersion: {newer}\nRequires-Python: {requires}\n",
        )
    old = datetime.now(tz=timezone.utc) - timedelta(days=60)
    app_data.embed_update_log("pip", series).write(
        UpdateLog(old, old, [NewVersion(name, old, old, "periodic")], True).to_dict()
    )
    full = python_version(sys.version_info)

    wheel = from_bundle("pip", None, series, [], app_data, False, os.environ, compatible_version=full)

    assert wheel is not None
    assert wheel.name == bundled.name


def test_discover_wheels_skips_unsupported(tmp_path: Path, pip_wheel: Callable[[str, str], Wheel]) -> None:
    pip_wheel("Requires-Python: >=3.99\n", "2.0")
    pip_wheel("", "1.0")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, "3.12")] == ["1.0"]


def test_discover_wheels_skips_unparsable_version(tmp_path: Path, pip_wheel: Callable[[str, str], Wheel]) -> None:
    pip_wheel("", "unparsable")
    pip_wheel("", "1.0")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, "3.12")] == ["1.0"]


def test_discover_wheels_skips_corrupt(
    tmp_path: Path, pip_wheel: Callable[[str, str], Wheel], caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "pip-2.0-py3-none-any.whl"
    path.write_bytes(b"not a zip")
    pip_wheel("", "1.0")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, "3.12")] == ["1.0"]
    assert f"skip {path}" in caplog.text


@pytest.mark.parametrize(
    "member",
    [pytest.param("pip/__init__.py", id="missing"), pytest.param("pip-2.0.dist-info/METADATA", id="invalid-utf8")],
)
def test_discover_wheels_skips_unreadable_metadata(
    tmp_path: Path, pip_wheel: Callable[[str, str], Wheel], member: str
) -> None:
    with zipfile.ZipFile(tmp_path / "pip-2.0-py3-none-any.whl", "w") as zip_file:
        zip_file.writestr(member, b"\xff")
    pip_wheel("", "1.0")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, "3.12")] == ["1.0"]


def test_discover_wheels_skips_corrupt_deflate(tmp_path: Path, pip_wheel: Callable[[str, str], Wheel]) -> None:
    path = tmp_path / "pip-2.0-py3-none-any.whl"
    member = "pip-2.0.dist-info/METADATA"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, "Name: pip")
    # Set the reserved block type in the first byte of the compressed stream.
    data = bytearray(path.read_bytes())
    data[data.index(member.encode()) + len(member)] = 0xFF
    path.write_bytes(data)
    pip_wheel("", "1.0")

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", None, "3.12")] == ["1.0"]


def test_from_path_rejects_unparsable_version(tmp_path: Path) -> None:
    assert Wheel.from_path(tmp_path / "pip-unparsable-py3-none-any.whl") is None


def test_has_version_rejects_unparsable_wheel_version(pip_wheel: Callable[[str, str], Wheel]) -> None:
    assert pip_wheel("", "unparsable").has_version("1.0") is False


@pytest.mark.parametrize(
    ("on_disk", "pinned"),
    [
        pytest.param("1.0", "1.0", id="exact"),
        pytest.param("1.0", "1.0.0", id="pin-trailing-zero"),
        pytest.param("1.0", "1.0.0.0", id="pin-two-trailing-zeros"),
        pytest.param("1.0.0", "1.0", id="wheel-trailing-zero"),
    ],
)
def test_discover_wheels_matches_equal_version(
    tmp_path: Path, pip_wheel: Callable[[str, str], Wheel], on_disk: str, pinned: str
) -> None:
    pip_wheel("", "1.0.1")
    pip_wheel("", "unparsable")
    pip_wheel("", on_disk)

    assert [wheel.version for wheel in discover_wheels(tmp_path, "pip", pinned, "3.12")] == [on_disk]


@pytest.fixture
def pip_wheel(tmp_path: Path) -> Callable[[str, str], Wheel]:
    def build(headers: str, version: str) -> Wheel:
        with zipfile.ZipFile(path := tmp_path / f"pip-{version}-py3-none-any.whl", "w") as zip_file:
            zip_file.writestr(
                f"pip-{version}.dist-info/METADATA", f"Metadata-Version: 2.1\nName: pip\nVersion: {version}\n{headers}"
            )
        return Wheel(path)

    return build
