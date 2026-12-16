from __future__ import annotations

import os
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from python_discovery import PythonInfo

from virtualenv.config.cli.parser import VirtualEnvOptions
from virtualenv.config.convert import BoolType, ListType
from virtualenv.config.ini import IniConfig
from virtualenv.create.via_global_ref.builtin.cpython.common import is_macos_brew
from virtualenv.run import cli_run, session_via_cli


@pytest.fixture
def _empty_conf(tmp_path, monkeypatch) -> None:
    conf = tmp_path / "conf.ini"
    monkeypatch.setenv(IniConfig.VIRTUALENV_CONFIG_FILE_ENV_VAR, str(conf))
    conf.write_text("[virtualenv]", encoding="utf-8")


@pytest.mark.usefixtures("_empty_conf")
def test_value_ok(monkeypatch) -> None:
    monkeypatch.setenv("VIRTUALENV_VERBOSE", "5")
    result = session_via_cli(["venv"])
    assert result.verbosity == 5


@pytest.mark.usefixtures("_empty_conf")
def test_value_bad(monkeypatch, caplog) -> None:
    monkeypatch.setenv("VIRTUALENV_VERBOSE", "a")
    result = session_via_cli(["venv"])
    assert result.verbosity == 2
    assert len(caplog.messages) == 1
    assert "env var VIRTUALENV_VERBOSE failed to convert" in caplog.messages[0]
    assert "invalid literal" in caplog.messages[0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(" true", True, id="leading_space"),
        pytest.param("true ", True, id="trailing_space"),
        pytest.param("\tFalse\n", False, id="tab_and_newline"),
    ],
)
def test_bool_value_with_surrounding_whitespace(value: str, expected: bool) -> None:
    assert BoolType(bool, bool).convert(value) is expected


@pytest.mark.usefixtures("_empty_conf")
def test_bool_env_var_with_surrounding_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIRTUALENV_SYSTEM_SITE_PACKAGES", " true")
    assert session_via_cli(["venv"]).creator.enable_system_site_package is True


def test_python_multi_value_prefer_newline_via_env_var(monkeypatch) -> None:
    options = VirtualEnvOptions()
    monkeypatch.setenv("VIRTUALENV_PYTHON", "python3\npython2,python27")
    session_via_cli(["venv"], options=options)
    assert options.python == ["python3", "python2,python27"]


@pytest.mark.parametrize("dest", ["python", "try_first_with"])
@pytest.mark.parametrize(
    "path",
    [
        pytest.param(f"feature{os.pathsep}x", id="path_separator"),
        pytest.param("fix\u2028x", id="line_separator"),
        pytest.param("fix\x85x", id="next_line"),
    ],
)
def test_interpreter_path_kept_whole_via_env_var(monkeypatch: pytest.MonkeyPatch, dest: str, path: str) -> None:
    options = VirtualEnvOptions()
    monkeypatch.setenv(f"VIRTUALENV_{dest.upper()}", f"{sys.executable}\n{path}")

    session_via_cli(["venv"], options=options)

    assert getattr(options, dest) == [sys.executable, path]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("a,b,c", ["a", "b", "c"], id="comma"),
        pytest.param("a\nb\nc", ["a", "b", "c"], id="newline"),
        pytest.param("a\nb,c", ["a", "b,c"], id="newline_wins_over_comma"),
        pytest.param("\na,b", ["a,b"], id="leading_newline_keeps_comma"),
        pytest.param("a,b\n", ["a", "b"], id="trailing_newline_keeps_comma_split"),
        pytest.param("a\r\nb\rc", ["a", "b", "c"], id="crlf_and_cr"),
        *(
            pytest.param(f"a{boundary}b\nc", [f"a{boundary}b", "c"], id=f"keeps_U+{ord(boundary):04X}")
            for boundary in "\v\f\x1c\x1d\x1e\x85\u2028\u2029"
        ),
        pytest.param(" a , b ", ["a", "b"], id="strips_whitespace"),
        pytest.param("a\n\nb", ["a", "b"], id="drops_blank_lines"),
        pytest.param("a", ["a"], id="single"),
        pytest.param(">=3.9,<3.10", [">=3.9,<3.10"], id="version_specifier"),
        pytest.param("python3.8, >=3.9,!=3.9.1,<3.12", ["python3.8", ">=3.9,!=3.9.1,<3.12"], id="specifier_after_name"),
        pytest.param("cpython>=3.9,<3.10", ["cpython>=3.9,<3.10"], id="specifier_with_implementation"),
        pytest.param("cpython>=3.9,pypy>=3.10", ["cpython>=3.9", "pypy>=3.10"], id="two_implementations_split"),
        pytest.param("python3,python27", ["python3", "python27"], id="names_still_split"),
        pytest.param("", [], id="empty"),
        pytest.param(b"a,b", ["a", "b"], id="bytes_comma"),
        pytest.param(b"a\nb", ["a", "b"], id="bytes_newline"),
        pytest.param(["a", "b"], ["a", "b"], id="list_passthrough"),
    ],
)
def test_split_values(value, expected) -> None:
    assert ListType(list, str).split_values(value) == expected


def test_extra_search_dir_via_env_var(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUALENV_EXTRA_SEARCH_DIR", str(f"a{os.linesep}0{os.linesep}b{os.pathsep}c"))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "c").mkdir()
    result = session_via_cli(["venv"])
    assert result.seeder.extra_search_dir == [Path("a").resolve(), Path("b").resolve(), Path("c").resolve()]


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot create a space-named directory")
def test_extra_search_dir_via_env_var_keeps_space_named_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("trusted", " ", "other"):
        (tmp_path / name).mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUALENV_EXTRA_SEARCH_DIR", f"trusted{os.pathsep} {os.pathsep}other")

    session = session_via_cli(["venv"])

    assert session.seeder.extra_search_dir == [tmp_path / name for name in ("trusted", " ", "other")]


@pytest.mark.parametrize(
    ("value", "directory_names"),
    [
        pytest.param(f"{os.pathsep}trusted", ("trusted",), id="leading"),
        pytest.param(f"trusted{os.pathsep}", ("trusted",), id="trailing"),
        pytest.param(f"trusted{os.pathsep}{os.pathsep}other", ("trusted", "other"), id="adjacent"),
    ],
)
def test_extra_search_dir_empty_item_does_not_select_cwd_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str, directory_names: tuple[str, ...]
) -> None:
    (tmp_path / "trusted").mkdir()
    (tmp_path / "other").mkdir()
    with ZipFile(tmp_path / "pip-99.0-py3-none-any.whl", "w") as wheel:
        wheel.writestr("pip/__init__.py", "")
        wheel.writestr("pip-99.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: pip\nVersion: 99.0\n")
        wheel.writestr("pip-99.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr("pip-99.0.dist-info/RECORD", "")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUALENV_EXTRA_SEARCH_DIR", value)

    session = cli_run([
        str(tmp_path / "env"),
        "--app-data",
        str(tmp_path / "cache"),
        "--no-periodic-update",
    ])

    assert next(session.creator.purelib.glob("pip-*.dist-info")).name != "pip-99.0.dist-info"
    assert session.seeder.extra_search_dir == [tmp_path / name for name in directory_names]


@pytest.mark.usefixtures("_empty_conf")
@pytest.mark.skipif(is_macos_brew(PythonInfo.current_system()), reason="no copy on brew")
def test_value_alias(monkeypatch, mocker) -> None:
    # imported with the test, which needs only this parser
    from virtualenv.config.cli.parser import VirtualEnvConfigParser  # ruff:ignore[import-outside-top-level]

    # the test patches the private _fix_default, which has no public accessor
    prev = VirtualEnvConfigParser._fix_default  # ruff:ignore[private-member-access]

    def func(self, action):
        if action.dest == "symlinks":
            action.default = True  # force symlink to be true
        elif action.dest == "copies":
            action.default = False  # force default copy to be False, we expect env-var to flip it
        return prev(self, action)

    mocker.patch("virtualenv.config.cli.parser.VirtualEnvConfigParser._fix_default", side_effect=func, autospec=True)

    monkeypatch.delenv("SYMLINKS", raising=False)
    monkeypatch.delenv("VIRTUALENV_COPIES", raising=False)
    monkeypatch.setenv("VIRTUALENV_ALWAYS_COPY", "1")
    result = session_via_cli(["venv"])
    assert result.creator.symlinks is False


@pytest.mark.usefixtures("_empty_conf")
@pytest.mark.parametrize(
    "value", [pytest.param("bash\npython", id="newline"), pytest.param("bash, python", id="comma")]
)
def test_activators_via_env_var(monkeypatch, value) -> None:
    monkeypatch.setenv("VIRTUALENV_ACTIVATORS", value)
    session = session_via_cli(["venv"])
    assert [type(activator).__name__ for activator in session.activators] == ["BashActivator", "PythonActivator"]
