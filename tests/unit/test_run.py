from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import tempfile
from copy import copy
from functools import partial
from pathlib import Path
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Final

import pytest
from python_discovery import PythonInfo

from virtualenv import __version__
from virtualenv.app_data import AppDataDiskFolder, ReadOnlyAppData
from virtualenv.config.cli.parser import VirtualEnvOptions
from virtualenv.create.via_global_ref.api import ViaGlobalRefApi, ViaGlobalRefMeta
from virtualenv.create.via_global_ref.venv import Venv
from virtualenv.run import cli_run, session_via_cli
from virtualenv.run.plugin.creators import CreatorSelector

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pytest_mock import MockerFixture, MockType

    from virtualenv.run.plugin.creators import CreatorInfo
    from virtualenv.run.session import Session


@pytest.fixture
def python_39(mocker: MockerFixture) -> None:
    interpreter = copy(PythonInfo.current_system())
    interpreter.version_info = interpreter.version_info._replace(minor=9)
    mocker.patch("virtualenv.discovery.builtin.get_interpreter", autospec=True, return_value=interpreter)


@pytest.mark.usefixtures("python_39")
@pytest.mark.parametrize("seed_args", [pytest.param([], id="seeded"), pytest.param(["--no-seed"], id="empty")])
def test_rejects_python_39_target(tmp_path: Path, seed_args: list[str]) -> None:
    with pytest.raises(RuntimeError, match=r"requires Python 3\.10 or later to create environments, got Python 3\.9"):
        cli_run([*seed_args, str(tmp_path / "env")])
    assert not (tmp_path / "env").exists()


@pytest.mark.usefixtures("python_39")
def test_creator_plugin_handles_python_39_target(tmp_path: Path, mocker: MockerFixture) -> None:
    class PluginCreator(ViaGlobalRefApi):
        @classmethod
        def can_create(cls, _interpreter: PythonInfo) -> ViaGlobalRefMeta:
            return ViaGlobalRefMeta()

        def create(self) -> None: ...

    builtin = CreatorSelector.options("virtualenv.create")
    mocker.patch.object(CreatorSelector, "options", autospec=True, return_value={**builtin, "plugin": PluginCreator})

    session = session_via_cli(["--no-seed", str(tmp_path / "env")])

    assert type(session.creator) is PluginCreator


@pytest.mark.skipif(not PythonInfo.current_system().has_venv, reason="stdlib venv is unavailable")
def test_creator_without_describer(tmp_path: Path, mocker: MockerFixture) -> None:
    interpreter = copy(PythonInfo.current_system())
    interpreter.implementation = "CustomPython"
    mocker.patch("virtualenv.discovery.builtin.get_interpreter", autospec=True, return_value=interpreter)

    options = VirtualEnvOptions()
    session = cli_run(["--no-seed", "--creator", "venv", str(tmp_path / "env")], options=options)

    assert isinstance(session.creator, Venv)
    assert options.describe is None
    assert session.creator.describe is None
    assert session.creator.exe.is_file()


@pytest.mark.parametrize(
    "option",
    [
        pytest.param(option, id=option.removeprefix("--"))
        for option in ("--prompt", "--activators", "--pip", "--setuptools")
    ],
)
def test_missing_option_value_does_not_create_app_data(
    tmp_path: Path, option: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as error:
        session_via_cli([option, "--app-data", str(tmp_path / "cache"), str(tmp_path / "env")])
    assert error.value.code == 2
    assert not (tmp_path / "cache").exists()
    assert capsys.readouterr().err == f"virtualenv: error: argument {option}: expected one argument\n"


def test_read_only_app_data_ignores_missing_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, give_app_data: Callable[[Path], list[str]]
) -> None:
    cache: Final[Path] = tmp_path / "cache"
    session_via_cli(["--app-data", str(cache), str(tmp_path / "warm")])  # discovery cannot fill a read-only cache
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", str(tmp_path / "default"))
    options: Final[VirtualEnvOptions] = VirtualEnvOptions()
    session_via_cli(["--read-only-app-data", *give_app_data(cache), str(tmp_path / "env")], options)
    assert (type(options.app_data), str(options.app_data)) == (ReadOnlyAppData, str(cache))


@pytest.mark.parametrize(
    "prepare_default",
    [
        pytest.param(lambda _: None, id="missing"),
        # a file in the way makes the default fall back to temporary app-data
        pytest.param(Path.touch, id="blocked"),
    ],
)
def test_given_app_data_leaves_default_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    give_app_data: Callable[[Path], list[str]],
    prepare_default: Callable[[Path], None],
) -> None:
    default_folder: Final[Path] = tmp_path / "default"
    prepare_default(default_folder)
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", str(default_folder / "cache"))
    cache: Final[Path] = tmp_path / "cache"
    options: Final[VirtualEnvOptions] = VirtualEnvOptions()
    session_via_cli([*give_app_data(cache), str(tmp_path / "env")], options)
    assert (type(options.app_data), str(options.app_data), (default_folder / "cache").exists()) == (
        AppDataDiskFolder,
        str(cache),
        False,
    )


def test_read_only_app_data_rejects_missing_given_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, give_app_data: Callable[[Path], list[str]]
) -> None:
    (tmp_path / "default").mkdir()
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", str(tmp_path / "default"))
    cache: Final[Path] = tmp_path / "cache"
    args: Final[list[str]] = ["--read-only-app-data", *give_app_data(cache), str(tmp_path / "env")]
    with pytest.raises(RuntimeError, match=rf"^read-only app data directory {re.escape(str(cache))} does not exist$"):
        session_via_cli(args)


def test_help_shows_default_app_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COLUMNS", "1000")
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", str(tmp_path))
    with pytest.raises(SystemExit) as context:
        cli_run(args=["--help"])
    assert (
        context.value.code,
        f"a data folder used as cache by the virtualenv (default: {tmp_path})" in capsys.readouterr().out,
    ) == (0, True)


@pytest.mark.parametrize(
    "help_arg",
    [
        pytest.param("--help", id="long"),
        pytest.param("-h", id="short"),
        pytest.param("--hel", id="abbreviated"),
        pytest.param("-vh", id="combined"),
    ],
)
def test_help_does_not_reset_app_data(tmp_path: Path, capsys: pytest.CaptureFixture[str], help_arg: str) -> None:
    cache: Final[Path] = tmp_path / "cache"
    cache.mkdir()
    marker: Final[Path] = cache / "marker.txt"
    marker.touch()
    with pytest.raises(SystemExit) as context:
        cli_run(args=["--app-data", str(cache), "--reset-app-data", help_arg])
    assert (context.value.code, marker.exists(), "usage: virtualenv" in capsys.readouterr().out) == (0, True, True)


def test_help_does_not_upgrade_embed_wheels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mocker: MockerFixture
) -> None:
    upgrade: Final[MockType] = mocker.patch("virtualenv.run.manual_upgrade", autospec=True, return_value=7)
    with pytest.raises(SystemExit) as context:
        cli_run(args=["--app-data", str(tmp_path / "cache"), "--upgrade-embed-wheels", "--help"])
    assert (context.value.code, upgrade.called, "usage: virtualenv" in capsys.readouterr().out) == (0, False, True)


def test_reset_still_runs_when_help_is_the_destination(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    cache: Final[Path] = tmp_path / "cache"
    cache.mkdir()
    marker: Final[Path] = cache / "marker.txt"
    marker.touch()
    session = cli_run(args=["--app-data", str(cache), "--reset-app-data", "--no-seed", "--", "--help"])
    assert (marker.exists(), session.creator.dest) == (False, tmp_path / "--help")


@pytest.mark.parametrize("override", [pytest.param("", id="empty"), pytest.param(" ", id="space")])
def test_reset_with_empty_app_data_override_resets_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, override: str
) -> None:
    monkeypatch.chdir(tmp_path)
    default_folder: Final[Path] = tmp_path / "cache"
    mocker.patch("virtualenv.app_data.cache_migration.user_cache_dir", autospec=True, return_value=str(default_folder))
    mocker.patch("virtualenv.app_data.cache_migration.user_data_dir", autospec=True, return_value=str(tmp_path / "old"))
    # a blank value used to make the working directory the cache, so the reset deleted it
    delete: Final[MockType] = mocker.patch("virtualenv.app_data.via_disk_folder.safe_delete_read_only", autospec=True)
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", override)
    session_via_cli(["--reset-app-data", str(tmp_path / "env")])
    assert delete.call_args_list == [mocker.call(default_folder)]


@pytest.mark.skipif(os.name != "nt", reason="Windows MAX_PATH")
def test_reset_app_data_removes_files_past_max_path(tmp_path: Path) -> None:
    cache: Final[Path] = tmp_path / "cache"
    # a seed image built through its short path holds files that only its long path reaches, past MAX_PATH
    image: Final[Path] = Path(f"\\\\?\\{cache}", "wheel", "i" * 120, "j" * 120)
    image.mkdir(parents=True)
    (image / "pip.py").write_text("", encoding="utf-8")

    session_via_cli(["--app-data", str(cache), "--reset-app-data", str(tmp_path / "env")])

    assert not Path(f"\\\\?\\{cache}", "wheel").exists()


_TEST_BLANK_APP_DATA_LEAVES_WORKING_DIRECTORY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"app data folder '.*' must not be empty or whitespace\n\Z"
)


@pytest.mark.parametrize(
    ("args", "env_vars"),
    [
        pytest.param(["--app-data", "", "--reset-app-data"], {}, id="empty"),
        pytest.param(["--app-data", " ", "--reset-app-data"], {}, id="space"),
        pytest.param(["--app-data", "\t", "--reset-app-data"], {}, id="tab"),
        pytest.param(["--reset-app-data"], {"VIRTUALENV_APP_DATA": " "}, id="space-env-var"),
        pytest.param(["--app-data", ""], {}, id="empty-without-reset"),
    ],
)
def test_blank_app_data_leaves_working_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
    env_vars: dict[str, str],
) -> None:
    monkeypatch.chdir(tmp_path)
    sentinel: Final[Path] = tmp_path / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit) as context:
        session_via_cli([*args, str(tmp_path / "env")], env={**os.environ, **env_vars})
    assert (
        context.value.code,
        sentinel.read_text(encoding="utf-8"),
        list(tmp_path.iterdir()),
        bool(_TEST_BLANK_APP_DATA_LEAVES_WORKING_DIRECTORY_PATTERN.search(capsys.readouterr().err)),
    ) == (2, "keep", [sentinel], True)


_TEST_APP_DATA_NOT_A_DIRECTORY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"argument --app-data: app data folder '.*' is not a directory\n\Z"
)


def test_app_data_that_is_a_file_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], give_app_data: Callable[[Path], list[str]]
) -> None:
    blocker: Final[Path] = tmp_path / "cache"
    blocker.write_text("", encoding="utf-8")

    with pytest.raises(SystemExit) as context:
        session_via_cli([*give_app_data(blocker), str(tmp_path / "env")])

    assert (
        context.value.code,
        bool(_TEST_APP_DATA_NOT_A_DIRECTORY_PATTERN.search(capsys.readouterr().err)),
        blocker.is_file(),
        (tmp_path / "env").exists(),
    ) == (2, True, True, False)


def _on_command_line(_: pytest.MonkeyPatch, folder: Path) -> list[str]:
    return ["--app-data", str(folder)]


def _in_environment(monkeypatch: pytest.MonkeyPatch, folder: Path) -> list[str]:
    monkeypatch.setenv("VIRTUALENV_APP_DATA", str(folder))
    return []


def _in_config_file(monkeypatch: pytest.MonkeyPatch, folder: Path) -> list[str]:
    (ini := folder.parent / "virtualenv.ini").write_text(f"[virtualenv]\napp_data = {folder}\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(ini))
    return []


@pytest.fixture(
    params=[
        pytest.param(_on_command_line, id="cli"),
        pytest.param(_in_environment, id="env-var"),
        pytest.param(_in_config_file, id="ini"),
    ]
)
def give_app_data(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Callable[[Path], list[str]]:
    return partial(request.param, monkeypatch)


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (root := tmp_path / "temp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.mark.parametrize(
    ("args", "error"),
    [
        pytest.param(["--creator", "missing"], SystemExit, id="unknown-creator"),
        pytest.param(["--activators", "missing"], SystemExit, id="unknown-activator"),
        # A path under this file cannot exist. A bare name makes discovery probe installed interpreters.
        pytest.param(["-p", str(Path(__file__) / "python")], RuntimeError, id="missing-interpreter"),
        pytest.param(["--upgrade-embed-wheels"], SystemExit, id="upgrade-embed-wheels"),
    ],
)
def test_failed_run_removes_temporary_app_data(  # ruff:ignore[too-many-arguments]  # fixtures plus the two parameters
    tmp_path: Path,
    temp_root: Path,
    mocker: MockerFixture,
    collect_garbage: Callable[[], None],
    args: list[str],
    error: type[BaseException],
) -> None:
    upgrade = mocker.patch("virtualenv.run.manual_upgrade", autospec=True, return_value=0)
    (blocker := tmp_path / "file").write_text("", encoding="utf-8")

    with pytest.raises(error):
        session_via_cli(["--app-data", str(blocker / "cache"), *args, str(tmp_path / "env")])
    upgrade.reset_mock()  # the recorded call would keep its store alive
    collect_garbage()

    assert list(temp_root.iterdir()) == []


def test_replaced_temporary_app_data_is_removed(
    tmp_path: Path, temp_root: Path, collect_garbage: Callable[[], None]
) -> None:
    (blocker := tmp_path / "file").write_text("", encoding="utf-8")
    options = VirtualEnvOptions()

    with session_via_cli(
        ["--app-data", str(blocker / "first"), "--app-data", str(blocker / "second"), str(tmp_path / "env")], options
    ):
        collect_garbage()
        assert list(temp_root.iterdir()) == [Path(options.app_data.lock.path)]


@pytest.mark.parametrize(
    "give", [pytest.param(_on_command_line, id="cli"), pytest.param(_in_environment, id="env-var")]
)
def test_uncreatable_app_data_leaves_no_temporary_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    give: Callable[[pytest.MonkeyPatch, Path], list[str]],
) -> None:
    blocker: Final[Path] = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")
    temp: Final[Path] = tmp_path / "temp"
    temp.mkdir()
    make_temp: Final[MockType] = mocker.patch(
        "virtualenv.app_data.via_tempdir.mkdtemp", autospec=True, side_effect=partial(mkdtemp, dir=temp)
    )

    # a folder below a file cannot be created, so the run falls back to temporary app-data and removes it at the end
    cli_run([*give(monkeypatch, blocker / "cache"), "--no-seed", str(tmp_path / "env")])

    assert (make_temp.call_count, list(temp.iterdir())) == (1, [])


def test_help(capsys) -> None:
    with pytest.raises(SystemExit) as context:
        cli_run(args=["-h", "-vvv"])
    assert context.value.code == 0

    out, err = capsys.readouterr()
    assert not err
    assert out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as context:
        cli_run(args=["--version"])
    assert context.value.code == 0

    content, err = capsys.readouterr()
    assert not err

    # the package file is read for the version check, so the import waits until here
    import virtualenv  # ruff:ignore[import-outside-top-level]

    assert content == f"virtualenv {__version__} from {virtualenv.__file__}\n"


@pytest.mark.parametrize(
    "location",
    [
        pytest.param(
            "/Users/me/my  tools/.local/pipx/venvs/virtualenv/lib/python3.15/site-packages/virtualenv/__init__.py",
            id="wider-than-terminal",
        ),
        pytest.param("/opt/50%done/virtualenv/__init__.py", id="percent"),
    ],
)
def test_version_prints_location_as_is(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, location: str
) -> None:
    mocker.patch(
        "virtualenv.config.cli.parser.shutil.get_terminal_size", autospec=True, return_value=os.terminal_size((40, 24))
    )
    monkeypatch.setattr("virtualenv.__file__", location)

    with pytest.raises(SystemExit) as context:
        cli_run(args=["--version"])

    assert context.value.code == 0
    assert capsys.readouterr() == (f"virtualenv {__version__} from {location}\n", "")


def test_version_without_stdout_goes_to_stderr(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdout", None)

    with pytest.raises(SystemExit) as context:
        cli_run(args=["--version"])

    assert context.value.code == 0
    assert capsys.readouterr().err.startswith(f"virtualenv {__version__} from ")


@pytest.mark.parametrize(("on", "records"), [pytest.param(True, False, id="on"), pytest.param(False, True, id="off")])
def test_logging_setup(caplog, on: bool, records: bool) -> None:
    caplog.set_level(logging.DEBUG)
    session_via_cli(["env"], setup_logging=on)
    # DEBUG only level output is generated during this phase, default output is WARN, so if on no records should be
    assert bool(caplog.records) is records


def test_invalid_discovery_method_via_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIRTUALENV_DISCOVERY", "pyenv")
    with pytest.raises(RuntimeError, match=r"discovery 'pyenv' is not available") as exc_info:
        session_via_cli(["env"])

    error_message = str(exc_info.value)
    assert "discovery 'pyenv' is not available" in error_message
    assert "Available discovery methods:" in error_message
    assert "builtin" in error_message
    assert "Is the plugin installed?" in error_message


def _option_in_environment(monkeypatch: pytest.MonkeyPatch, _: Path, key: str, value: str) -> None:
    monkeypatch.setenv(f"VIRTUALENV_{key.upper()}", value)


def _option_in_config_file(monkeypatch: pytest.MonkeyPatch, folder: Path, key: str, value: str) -> None:
    (ini := folder / "virtualenv.ini").write_text(f"[virtualenv]\n{key} = {value}\n", encoding="utf-8")
    monkeypatch.setenv("VIRTUALENV_CONFIG_FILE", str(ini))


@pytest.mark.parametrize(
    ("set_option", "option", "value"),
    [
        pytest.param(_option_in_environment, "creator", "nope", id="creator-env"),
        pytest.param(_option_in_environment, "creator", "builtin ", id="creator-env-trailing-space"),
        pytest.param(_option_in_config_file, "creator", "nope", id="creator-ini"),
        pytest.param(_option_in_config_file, "creator", "", id="creator-ini-empty"),
        pytest.param(_option_in_environment, "seeder", "nope", id="seeder-env"),
        pytest.param(_option_in_environment, "seeder", "pip ", id="seeder-env-trailing-space"),
        pytest.param(_option_in_config_file, "seeder", "nope", id="seeder-ini"),
    ],
    indirect=["set_option"],
)
def test_invalid_plugin_outside_cli(
    tmp_path: Path,
    current_creators: CreatorInfo,
    set_option: Callable[[str, str], None],
    option: str,
    value: str,
) -> None:
    set_option(option, value)
    with pytest.raises(RuntimeError) as error:
        session_via_cli([str(tmp_path / "env")])
    spec: Final[str] = PythonInfo.current_system().spec
    available: Final[str] = ", ".join(sorted(current_creators.key_to_class))
    assert (
        str(error.value)
        == {
            "creator": (
                f"creator {value!r} is not available for {spec}. Available creators: {available}. Is the plugin installed?"
            ),
            "seeder": f"seeder {value!r} is not available. Available seeders: app-data, pip. Is the plugin installed?",
        }[option]
    )


@pytest.fixture
def set_option(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[[str, str], None]:
    return partial(request.param, monkeypatch, tmp_path)


@pytest.mark.parametrize("option", [pytest.param("--prompt", id="prompt"), pytest.param("--pip", id="pip")])
def test_missing_option_value_precedes_interpreter_query(tmp_path: Path, option: str, mocker: MockerFixture) -> None:
    executable: Final[Path] = tmp_path / "python"
    shutil.copy2(sys.executable, executable)
    process: Final[MockType] = mocker.patch(
        "python_discovery._cached_py_info.Popen", autospec=True, side_effect=AssertionError("interpreter query started")
    )
    with pytest.raises(SystemExit) as context:
        session_via_cli([option, "--python", str(executable), str(tmp_path / "env")])
    assert context.value.code == 2
    process.assert_not_called()


@pytest.mark.parametrize(
    ("leading", "trailing"),
    [
        pytest.param([], ["--no-periodic-update", "-p", sys.executable], id="nox"),
        pytest.param(["--prompt=env", f"--python={sys.executable}"], [], id="pipenv"),
    ],
)
def test_component_option_before_discovery_option(tmp_path: Path, leading: list[str], trailing: list[str]) -> None:
    session: Final[Session] = session_via_cli([*leading, str(tmp_path / "env"), *trailing])
    assert session.creator.dest == tmp_path / "env"


def test_cli_run_accepts_read_only_env(tmp_path: Path, read_only_environ: Mapping[str, str]) -> None:
    session: Final[Session] = cli_run([str(tmp_path / "env"), "--no-seed"], env=read_only_environ)
    assert session.creator.debug is not None
