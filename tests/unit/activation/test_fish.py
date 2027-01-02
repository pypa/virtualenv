from __future__ import annotations

import os
import shutil
import subprocess
import sys
from argparse import Namespace
from types import SimpleNamespace
from typing import TYPE_CHECKING, Final

import pytest

from virtualenv.activation import FishActivator
from virtualenv.info import IS_WIN
from virtualenv.run import cli_run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_FISH: Final[str | None] = shutil.which("fish")


@pytest.mark.skipif(IS_WIN or _FISH is None, reason="fish is required")
@pytest.mark.parametrize("original", [pytest.param("", id="empty"), pytest.param("/some/pythonhome", id="path")])
def test_fish_restores_pythonhome(tmp_path: Path, original: str) -> None:
    session = cli_run(["--no-seed", "--activators", "fish", str(tmp_path / "env")])
    result = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            (
                f"source '{session.creator.bin_dir / 'activate.fish'}'; set -q PYTHONHOME; echo $status; "
                "deactivate; set -q PYTHONHOME; echo $status; printenv PYTHONHOME"
            ),
        ],
        env={**os.environ, "PYTHONHOME": original},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert (result.returncode, result.stdout, result.stderr) == (0, f"1\n0\n{original}\n", "")


@pytest.mark.skipif(IS_WIN or _FISH is None, reason="fish is required")
@pytest.mark.parametrize(
    ("name", "backup", "original", "inherited"),
    [
        pytest.param("PATH", "_OLD_VIRTUAL_PATH", f"/child{os.pathsep}{os.environ['PATH']}", "/parent", id="path"),
        pytest.param("PYTHONHOME", "_OLD_VIRTUAL_PYTHONHOME", "/child", "/parent", id="pythonhome"),
        pytest.param("PKG_CONFIG_PATH", "_OLD_PKG_CONFIG_PATH", "/child", "/parent", id="pkg-config-path"),
        # an empty backup makes deactivate erase the variable
        pytest.param("PKG_CONFIG_PATH", "_OLD_PKG_CONFIG_PATH", "/child", "", id="pkg-config-path-empty"),
        pytest.param("TCL_LIBRARY", "_OLD_VIRTUAL_TCL_LIBRARY", "/child", "/parent", id="tcl-library"),
        pytest.param("TK_LIBRARY", "_OLD_VIRTUAL_TK_LIBRARY", "/child", "/parent", id="tk-library"),
    ],
)
def test_fish_activation_ignores_inherited_backup(
    tmp_path: Path, name: str, backup: str, original: str, inherited: str
) -> None:
    session = cli_run(["--no-seed", "--activators", "fish", str(tmp_path / "env")])
    result = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            f"source '{session.creator.bin_dir / 'activate.fish'}'; deactivate; printf %s \"${name}\"",
        ],
        env={**os.environ, name: original, backup: inherited},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, original, "")


@pytest.mark.skipif(IS_WIN or _FISH is None, reason="fish is required")
def test_fish_child_shell_keeps_its_path(tmp_path: Path) -> None:
    parent, child = (
        cli_run(["--no-seed", "--activators", "fish", str(tmp_path / name)]).creator for name in ("parent", "child")
    )
    script = tmp_path / "child.fish"
    script.write_text(
        f"set -gx PATH /child $PATH\nsource '{child.bin_dir / 'activate.fish'}'\necho $PATH[1..3]\n", encoding="utf-8"
    )
    result = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            f"source '{parent.bin_dir / 'activate.fish'}'; '{_FISH}' --no-config '{script}'",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{child.bin_dir} /child {parent.bin_dir}\n", "")


@pytest.mark.skipif(IS_WIN or _FISH is None, reason="fish is required")
def test_fish_switching_environments_restores_path(tmp_path: Path) -> None:
    first, second = (
        cli_run(["--no-seed", "--activators", "fish", str(tmp_path / name)]).creator for name in ("first", "second")
    )
    result = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            (
                f"set --path original $PATH; source '{first.bin_dir / 'activate.fish'}'; "
                f"source '{second.bin_dir / 'activate.fish'}'; contains '{first.bin_dir}' $PATH; echo $status; "
                'deactivate; test "$PATH" = "$original"; echo $status'
            ),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n0\n", "")


@pytest.mark.skipif(IS_WIN or _FISH is None, reason="fish is required")
@pytest.mark.parametrize(
    "value",
    [
        pytest.param("", id="empty"),
        pytest.param("plain text", id="space"),
        pytest.param("café's", id="unicode-apostrophe"),
        pytest.param("café\\path", id="unicode-backslash"),
    ],
)
def test_fish_quote_preserves_literal(value: str) -> None:
    result: Final[subprocess.CompletedProcess[str]] = subprocess.run(
        [_FISH, "--no-config"],
        input=f"printf '%s' {FishActivator.quote(value)}\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    assert result.stdout == value


def _fish_3_with_gbk_locale() -> bool:
    return (
        _FISH is not None
        and subprocess.check_output([_FISH, "--version"], text=True, encoding="utf-8").startswith("fish, version 3.")
        and "zh_CN.gbk" in subprocess.check_output(["locale", "-a"], text=True, encoding="utf-8").splitlines()
    )


@pytest.mark.skipif(IS_WIN or not _fish_3_with_gbk_locale(), reason="needs fish 3 and the zh_CN.gbk locale")
@pytest.mark.parametrize("value", [pytest.param("中's", id="apostrophe"), pytest.param("中\\path", id="backslash")])
def test_fish_quote_preserves_legacy_locale_bytes(value: str) -> None:
    result: Final[subprocess.CompletedProcess[bytes]] = subprocess.run(
        [_FISH, "--no-config"],
        input=f"printf '%s' {FishActivator.quote(value)}\n".encode(),
        env={**os.environ, "LC_ALL": "zh_CN.gbk"},
        capture_output=True,
        timeout=30,
        check=True,
    )
    assert result.stdout == value.encode()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("café's", "'café'\\''s'", id="apostrophe"),
        pytest.param("café\\path", "'café'\\\\'path'", id="backslash"),
    ],
)
def test_fish_quote_separates_escapes(value: str, expected: str) -> None:
    assert FishActivator.quote(value) == expected


@pytest.fixture
def rendered_activate_fish(tmp_path: Path) -> Callable[[str | None, str | None], Path]:
    def render(tcl_lib: str | None, tk_lib: str | None) -> Path:
        creator = SimpleNamespace(
            dest=tmp_path,
            bin_dir=tmp_path / "bin",
            interpreter=SimpleNamespace(tcl_lib=tcl_lib, tk_lib=tk_lib),
            pyenv_cfg={},
            env_name="my-env",
        )
        creator.bin_dir.mkdir()
        FishActivator(Namespace(prompt=None)).generate(creator)
        return creator.bin_dir / "activate.fish"

    return render


@pytest.mark.parametrize(
    ("tcl_lib", "tk_lib", "expected_lines"),
    [
        pytest.param(
            "/path/to/tcl",
            "/path/to/tk",
            ["set -gx TCL_LIBRARY '/path/to/tcl'\n", "set -gx TK_LIBRARY '/path/to/tk'\n"],
            id="present",
        ),
        pytest.param(
            "/Program Files/tcl",
            "/Program Files/tk",
            ["set -gx TCL_LIBRARY '/Program Files/tcl'\n", "set -gx TK_LIBRARY '/Program Files/tk'\n"],
            id="spaces",
        ),
        pytest.param(
            None,
            None,
            ["if test -n ''\n  set -gx _OLD_VIRTUAL_TCL_LIBRARY", "if test -n ''\n  set -gx _OLD_VIRTUAL_TK_LIBRARY"],
            id="missing",
        ),
    ],
)
def test_fish_tkinter_generation(
    rendered_activate_fish: Callable[[str | None, str | None], Path],
    tcl_lib: str | None,
    tk_lib: str | None,
    expected_lines: list[str],
) -> None:
    content = rendered_activate_fish(tcl_lib, tk_lib).read_text(encoding="utf-8")

    assert 'set -gx _OLD_PKG_CONFIG_PATH "$PKG_CONFIG_PATH"' in content
    assert 'set -gx PKG_CONFIG_PATH "$VIRTUAL_ENV/lib/pkgconfig:$PKG_CONFIG_PATH"' in content
    assert "set -e _OLD_PKG_CONFIG_PATH" in content
    assert [line for line in expected_lines if line not in content] == []


@pytest.mark.skipif(IS_WIN, reason="fish is not available on Windows")
@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_fish_tkinter_path_does_not_run_commands(
    rendered_activate_fish: Callable[[str | None, str | None], Path], tmp_path: Path
) -> None:
    marker = tmp_path / "PWNED"
    script = rendered_activate_fish(f"/tcl/(touch {marker})/lib", "/tk/lib")

    subprocess.run([_FISH, "-c", f"source '{script}'"], capture_output=True, text=True, timeout=60, check=False)

    assert not marker.exists()


@pytest.mark.skipif(IS_WIN, reason="fish is not available on Windows")
@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
@pytest.mark.parametrize(
    ("prompt_args", "env_name"),
    [
        pytest.param(["--prompt", r"x\'$(touch PWNED)'\'"], "env", id="prompt-backslash-quote"),
        pytest.param([], r"x\'$(touch PWNED)'\'", id="dirname-backslash-quote"),
    ],
)
def test_fish_activate_does_not_run_commands(
    tmp_path: Path, current_fastest: str, prompt_args: list[str], env_name: str
) -> None:
    dest = tmp_path / env_name
    args = [
        "--without-pip",
        str(dest),
        "--creator",
        current_fastest,
        "--no-periodic-update",
        "--activators",
        "fish",
        *prompt_args,
    ]
    cli_run(args)
    (work_dir := tmp_path / "workdir").mkdir()

    # the path is passed as an argument so the driver cannot expand a payload dir name while locating the script
    result = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            'source $argv[1]; printf "%s" "$VIRTUAL_ENV"',
            str(dest / "bin" / "activate.fish"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(work_dir),
        timeout=60,
        check=False,
    )

    assert not (work_dir / "PWNED").exists()
    assert result.stdout == str(dest), result.stderr


@pytest.mark.skipif(IS_WIN, reason="fish is not available on Windows")
@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
@pytest.mark.parametrize(
    ("original", "expected"),
    [
        pytest.param("", "", id="empty"),
        # fish joins a path variable with colons when it is expanded inside quotes
        pytest.param("/usr/bin /bin", "/usr/bin:/bin", id="populated"),
    ],
)
def test_fish_deactivate_restores_path(tmp_path, current_fastest, original, expected) -> None:
    dest = tmp_path / "venv"
    cli_run([
        "--without-pip",
        str(dest),
        "--creator",
        current_fastest,
        "--no-periodic-update",
        "--activators",
        "fish",
    ])

    out = subprocess.run(
        [
            _FISH,
            "--no-config",
            "-c",
            f"set -gx PATH {original}\nsource '{dest / 'bin' / 'activate.fish'}'\ndeactivate\necho \"PATH=<$PATH>\"\n",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    ).stdout

    assert out == f"PATH=<{expected}>\n"


@pytest.mark.skipif(IS_WIN, reason="fish is not available on Windows")
@pytest.mark.skipif(_FISH is None, reason="fish is not installed")
def test_fish_prompt_survives_shadowed_source(activation_python, tmp_path) -> None:
    # A user function shadowing `.`/`source` must not hijack the prompt's exit-status restore. Source a copy of the
    # rendered script from an ASCII path so the driver avoids the venv path's special characters.
    script = tmp_path / "activate.fish"
    rendered = activation_python.creator.bin_dir / "activate.fish"
    script.write_text(rendered.read_text(encoding="utf-8"), encoding="utf-8")
    start, trap = tmp_path / "start", tmp_path / "trap"
    start.mkdir()
    trap.mkdir()
    driver = tmp_path / "driver.fish"
    driver.write_text(
        f"cd '{start}'\nfunction . ; cd '{trap}' ; end\nsource '{script}'\nfish_prompt\necho \"PWD=$PWD\"\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [_FISH, str(driver)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True
    ).stdout
    assert f"PWD={start}\n" in out, out


@pytest.mark.slow
@pytest.mark.skipif(IS_WIN, reason="we have not setup fish in CI yet")
def test_fish(activation_tester_class, activation_tester, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    fish_conf_dir = tmp_path / ".config" / "fish"
    fish_conf_dir.mkdir(parents=True)
    (fish_conf_dir / "config.fish").write_text("", encoding="utf-8")

    class Fish(activation_tester_class):
        def __init__(self, session) -> None:
            super().__init__(FishActivator, session, "fish", "activate.fish", "fish")

        def _get_test_lines(self, activate_script):
            names = ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT", "PATH", "TCL_LIBRARY", "TK_LIBRARY", "PKG_CONFIG_PATH")
            return [
                self.print_state(names),
                self.activate_call(activate_script),
                self.print_state(names),
                self.print_prompt(),
                # \\ loads documentation from the virtualenv site packages
                self.pydoc_call,
                self.deactivate,
                self.print_state(names),
                "",  # just finish with an empty new line
            ]

        def print_prompt(self) -> str:
            return "fish_prompt"

        def assert_output(self, out, raw, _) -> None:
            # Compare _get_test_lines() with the expected values.
            assert out[0], raw
            assert out[1] == "None", raw
            assert out[2] == "None", raw
            self.assert_tcl_tk_library(out[4:6], out[11:13], out[-3:-1], raw)
            self.assert_pkg_config_path(out[6], out[13], out[-1], raw)
            # self.activate_call(activate_script) runs at this point
            expected = self._creator.exe.parent / os.path.basename(sys.executable)
            assert self.norm_path(out[7]) == self.norm_path(expected), raw
            assert self.norm_path(out[8]) == self.norm_path(self._creator.dest).replace("\\\\", "\\"), raw
            assert out[9] == self._creator.env_name
            # Some attempts to test the prompt output print more than 1 line.
            # So we need to check if the prompt exists on any of them.
            prompt_text = f"({self._creator.env_name}) "
            assert any(prompt_text in line for line in out[14:-8]), raw

            assert out[-8] == "wrote pydoc_test.html", raw
            content = tmp_path / "pydoc_test.html"
            assert content.exists(), raw
            # post deactivation, same as before
            assert out[-7] == out[0], raw
            assert out[-6] == "None", raw
            assert out[-5] == "None", raw

            # Check that the PATH is restored
            assert out[3] == out[-4], raw
            # Check that PATH changed after activation
            assert out[3] != out[10], raw

    activation_tester(Fish)
