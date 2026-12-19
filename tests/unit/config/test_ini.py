from __future__ import annotations

import codecs
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

import pytest

from virtualenv.config.cli.parser import VirtualEnvOptions
from virtualenv.config.ini import IniConfig
from virtualenv.info import IS_PYPY, IS_WIN, fs_supports_symlink
from virtualenv.run import session_via_cli

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from virtualenv.create.creator import Creator
    from virtualenv.create.via_global_ref.api import ViaGlobalRefApi
    from virtualenv.run.session import Session


@pytest.mark.skipif(not fs_supports_symlink(), reason="symlink is not supported")
@pytest.mark.xfail(
    # https://doc.pypy.org/en/latest/install.html?highlight=symlink#download-a-pre-built-pypy
    IS_PYPY and IS_WIN,
    reason="symlink is not supported",
)
def test_ini_can_be_overwritten_by_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_ini: Final[Path] = tmp_path / "conf.ini"
    custom_ini.write_text("[virtualenv]\ncopies = True\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(custom_ini))

    assert cast("ViaGlobalRefApi", session_via_cli(["venv", "--symlinks"]).creator).symlinks is True


def test_ini_that_fails_to_parse_is_ignored(invalid_ini: Path) -> None:
    config: Final[IniConfig] = IniConfig(env={"VIRTUALENV_CONFIG_FILE": str(invalid_ini)})
    assert (bool(config), config.has_virtualenv_section) == (False, False)


def test_ini_that_fails_to_parse_is_reported(invalid_ini: Path) -> None:
    config: Final[IniConfig] = IniConfig(env={"VIRTUALENV_CONFIG_FILE": str(invalid_ini)})
    assert config.epilog == (
        f"\nconfig file {invalid_ini.resolve()} failed to parse (changed via env var VIRTUALENV_CONFIG_FILE)"
    )


def test_ini_that_fails_to_parse_is_logged(invalid_ini: Path, caplog: pytest.LogCaptureFixture) -> None:
    IniConfig(env={"VIRTUALENV_CONFIG_FILE": str(invalid_ini)})
    assert [(record.levelno, record.message.split(" because ")[0]) for record in caplog.records] == [
        (logging.ERROR, f"failed to read config file {invalid_ini}")
    ]


@pytest.mark.skipif(IS_WIN, reason="Windows filenames cannot contain line breaks")
def test_ini_logs_home_on_one_line(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    home = tmp_path / "home\r\nextra"
    home.mkdir()
    (home / "conf.ini").write_text("invalid", encoding="utf-8")

    IniConfig(env={"VIRTUALENV_CONFIG_FILE": "~/conf.ini", "HOME": str(home)})

    (message,) = caplog.messages
    assert message.splitlines() == [message]
    assert r"home\r\nextra/conf.ini" in message


def test_ini_empty_env_var_uses_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    mocker.patch("virtualenv.config.ini.user_config_dir", autospec=True, return_value=str(tmp_path / "config"))

    config: Final[IniConfig] = IniConfig(env={"VIRTUALENV_CONFIG_FILE": ""})

    assert (config.epilog, caplog.records) == (
        f"\nconfig file {tmp_path / 'config' / 'virtualenv.ini'} missing (change via env var VIRTUALENV_CONFIG_FILE)",
        [],
    )


@pytest.mark.parametrize(
    "no_home",
    [
        pytest.param("~/.config/virtualenv", id="unexpanded"),
        pytest.param("./~/.config/virtualenv", id="relative"),
        pytest.param(RuntimeError("no home directory"), id="unavailable"),
    ],
)
def test_ini_without_home_ignores_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, no_home: str | RuntimeError
) -> None:
    config_file = tmp_path / "~/.config/virtualenv/virtualenv.ini"
    config_file.parent.mkdir(parents=True)
    config_file.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    mocker.patch("virtualenv.config.ini.user_config_dir", autospec=True, side_effect=[no_home])

    config = IniConfig(env={})

    assert (config.config_file, config.has_config_file, bool(config), config.epilog) == (
        None,
        False,
        False,
        "\nconfig file unavailable without a home directory (change via env var VIRTUALENV_CONFIG_FILE)",
    )


def test_ini_explicit_path_without_home(tmp_path: Path, mocker: MockerFixture) -> None:
    config_file = tmp_path / "virtualenv.ini"
    config_file.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")
    mocker.patch("virtualenv.config.ini.user_config_dir", autospec=True, side_effect=RuntimeError("no home directory"))

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": str(config_file)})

    assert (config.config_file, config.has_config_file, bool(config)) == (config_file, True, True)


def test_ini_that_fails_to_parse_does_not_break_the_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # configparser reads clear = True before it hits the bad line, and the CLI must not apply that partial result
    (invalid_ini := tmp_path / "conf.ini").write_bytes(b"[virtualenv]\nclear = True\ninvalid\n")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(invalid_ini))

    assert session_via_cli(["venv"]).creator.clear is False


@pytest.fixture(
    params=[
        pytest.param(b"no section header\n", id="missing-header"),
        pytest.param(b"[virtualenv]\nclear = True\ninvalid\n", id="partial-parse"),
        pytest.param(b"[virtualenv]\nclear = True\nclear = False\n", id="duplicate-option"),
        pytest.param(b"[virtualenv]\nclear = True\n[virtualenv]\n", id="duplicate-section"),
        pytest.param(b"[virtualenv]\nclear = True\n\xff", id="invalid-utf8"),
    ]
)
def invalid_ini(tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_bytes(request.param)
    return config_file


@pytest.mark.parametrize(
    "method",
    [pytest.param("exists", id="stat"), pytest.param("resolve", id="resolve"), pytest.param("open", id="read")],
)
def test_ini_filesystem_error_is_ignored(tmp_path: Path, mocker: MockerFixture, method: str) -> None:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")
    mocker.patch.object(Path, method, autospec=True, side_effect=PermissionError("access denied"))

    config: Final[IniConfig] = IniConfig(env={"VIRTUALENV_CONFIG_FILE": str(config_file)})

    assert (bool(config), config.has_config_file, config.has_virtualenv_section) == (False, None, False)


@pytest.mark.parametrize("prefix", [pytest.param(b"", id="utf8"), pytest.param(codecs.BOM_UTF8, id="utf8-bom")])
def test_ini_utf8_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: bytes) -> None:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_bytes(prefix + b"[virtualenv]\nclear = True\n")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(config_file))

    assert session_via_cli(["venv"]).creator.clear is True


@pytest.mark.parametrize(
    "prompt",
    [
        pytest.param("50% done", id="percent"),
        pytest.param("100%", id="trailing-percent"),
        pytest.param("50%% done", id="double-percent"),
        pytest.param("%(clear)s", id="reference"),
    ],
)
def test_ini_value_is_read_literally(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompt: str) -> None:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_text(f"[virtualenv]\nclear = True\nprompt = {prompt}\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(config_file))

    creator: Final[Creator] = session_via_cli(["venv"]).creator
    assert (creator.prompt, creator.clear) == (prompt, True)


def test_ini_activators_on_separate_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_ini: Final[Path] = tmp_path / "conf.ini"
    custom_ini.write_text("[virtualenv]\nactivators =\n    bash\n    python\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(custom_ini))

    session: Final[Session] = session_via_cli([str(tmp_path / "venv")])

    assert [type(activator).__name__ for activator in session.activators] == ["BashActivator", "PythonActivator"]


@pytest.mark.parametrize(
    ("ini", "dest", "expected"),
    [
        pytest.param(
            f"python =\n    {sys.executable}\n    build{os.pathsep}2/bin/python3",
            "python",
            [sys.executable, f"build{os.pathsep}2/bin/python3"],
            id="python_path_separator",
        ),
        pytest.param(
            f"try_first_with = build{os.pathsep}2/bin/python3",
            "try_first_with",
            [f"build{os.pathsep}2/bin/python3"],
            id="try_first_with_path_separator",
        ),
        pytest.param("try_first_with = fix\u2028x", "try_first_with", ["fix\u2028x"], id="line_separator"),
        pytest.param(
            f"extra_search_dir = a{os.pathsep}b",
            "extra_search_dir",
            [Path("a"), Path("b")],
            id="extra_search_dir_splits",
        ),
    ],
)
def test_ini_list_option_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ini: str, dest: str, expected: list[str | Path]
) -> None:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_text(f"[virtualenv]\n{ini}\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(config_file))
    options: Final[VirtualEnvOptions] = VirtualEnvOptions()

    session_via_cli(["venv"], options=options)

    assert getattr(options, dest) == expected


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (home := tmp_path / "users" / "home").mkdir(parents=True)
    (work := tmp_path / "work").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(work)
    return home


def test_ini_env_var_path_expands_home(home: Path) -> None:
    config_file = home / "conf.ini"
    config_file.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": "~/conf.ini"})

    assert (config.config_file, config.has_config_file, bool(config)) == (config_file.resolve(), True, True)


@pytest.mark.parametrize(
    "value", [pytest.param("~/conf.ini", id="single-slash"), pytest.param("~//conf.ini", id="double-slash")]
)
def test_ini_env_var_path_strips_extra_separators(home: Path, value: str) -> None:
    config_file = home / "conf.ini"
    config_file.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")
    home_with_sep = f"{home}{os.sep}"

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": value, "HOME": home_with_sep, "USERPROFILE": home_with_sep})

    assert (config.config_file, config.has_config_file, bool(config)) == (config_file.resolve(), True, True)


@pytest.mark.parametrize("value", [pytest.param("~", id="bare"), pytest.param("~/", id="trailing-slash")])
def test_ini_env_var_bare_tilde_returns_home(home: Path, value: str) -> None:
    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": value})

    assert config.config_file == home.resolve()


@pytest.mark.skipif(IS_WIN, reason="POSIX root home")
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("~/conf.ini", "/conf.ini", id="single-slash"),
        pytest.param("~//conf.ini", "/conf.ini", id="double-slash"),
        pytest.param("~", "/", id="bare"),
    ],
)
def test_ini_tilde_root_home(value: str, expected: str, mocker: MockerFixture) -> None:
    mocker.patch.object(Path, "exists", autospec=True, return_value=False)

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": value, "HOME": "/"})

    assert config.config_file == Path(expected)


def test_ini_uses_callers_home(home: Path, tmp_path: Path) -> None:
    (home / "conf.ini").write_text("[virtualenv]\nclear = True\n", encoding="utf-8")
    (tmp_path / "conf.ini").write_text("[virtualenv]\nprompt = caller\n", encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "VIRTUALENV_CONFIG_FILE": "~/conf.ini"}

    creator = session_via_cli(["venv"], env=env).creator

    assert (creator.prompt, creator.clear) == ("caller", False)


def test_ini_unresolved_home(monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture) -> None:
    monkeypatch.delenv("USERPROFILE", raising=False)
    monkeypatch.delenv("HOME", raising=False)
    mocker.patch("os.path.expanduser", autospec=True, return_value="~")

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": "~/conf.ini"})

    assert (config.config_file, config.has_config_file, bool(config)) == (None, False, False)


@pytest.mark.parametrize(
    "directory",
    [pytest.param(".", id="relative"), pytest.param("", id="empty"), pytest.param("C:", id="drive-relative")],
)
def test_ini_home_override_ignores_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", directory)
    monkeypatch.setenv("USERPROFILE", directory)
    (tmp_path / "conf.ini").write_text("[virtualenv]\nclear = True\n", encoding="utf-8")

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": "~/conf.ini"})

    assert (config.config_file, config.has_config_file, bool(config)) == (None, False, False)


@pytest.mark.parametrize("directory", [pytest.param("./~", id="literal"), pytest.param("~guest", id="other-user")])
def test_ini_literal_tilde_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: str) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / directory / "conf.ini"
    path.parent.mkdir()
    path.write_text("[virtualenv]\nclear = True\n", encoding="utf-8")

    config = IniConfig(env={"VIRTUALENV_CONFIG_FILE": f"{directory}/conf.ini"})

    assert (config.config_file, bool(config)) == (path.resolve(), True)


def test_ini_path_options_expand_user(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (home / "wheels").mkdir()
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_text("[virtualenv]\napp_data = ~/cache\nextra_search_dir = ~/wheels\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(config_file))

    session: Final[Session] = session_via_cli(["venv"])

    assert (str(session.seeder.app_data), session.seeder.extra_search_dir) == (str(home / "cache"), [home / "wheels"])
    assert list((tmp_path / "work").iterdir()) == []


def test_override_app_data_expands_user(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", "~/override")

    session: Final[Session] = session_via_cli(["venv"])

    assert str(session.seeder.app_data) == str(home / "override")
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("folder", [pytest.param("~", id="home"), pytest.param("~/..", id="parent")])
def test_reset_app_data_preserves_home(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str
) -> None:
    config_file: Final[Path] = tmp_path / "conf.ini"
    config_file.write_text(f"[virtualenv]\napp_data = {folder}\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(config_file))
    (sentinel := home / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(RuntimeError, match="refusing to delete the home directory"):
        session_via_cli(["--reset-app-data", "venv"])

    assert sentinel.read_text(encoding="utf-8") == "keep"


@pytest.mark.skipif(not fs_supports_symlink(), reason="symlink is not supported")
@pytest.mark.parametrize("folder", [pytest.param("~", id="target"), pytest.param("~/..", id="parent")])
def test_reset_app_data_preserves_home_link(home: Path, tmp_path: Path, folder: str) -> None:
    home.rename(target := tmp_path / "storage")
    home.parent.rename(users := tmp_path / "profiles")
    home.parent.symlink_to(users, target_is_directory=True)
    home.symlink_to(target, target_is_directory=True)

    with pytest.raises(RuntimeError, match="refusing to delete the home directory"):
        session_via_cli(["--app-data", folder, "--reset-app-data", "venv"])

    assert home.samefile(target)


@pytest.mark.usefixtures("home")
def test_named_user_paths_stay_relative(tmp_path: Path) -> None:
    work: Final[Path] = tmp_path / "work"
    (work / "~root" / "wheels").mkdir(parents=True)

    session: Final[Session] = session_via_cli([
        "venv",
        "--app-data",
        "~root/cache",
        "--extra-search-dir",
        "~root/wheels",
    ])

    assert (str(session.seeder.app_data), session.seeder.extra_search_dir) == (
        str(work / "~root/cache"),
        [work / "~root/wheels"],
    )
