from __future__ import annotations

import gc
import logging
import os
import shutil
import sys
from argparse import ArgumentTypeError
from collections import abc
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Final

import pytest
from python_discovery import PythonInfo

from virtualenv.app_data import AppDataDiskFolder
from virtualenv.info import IS_GRAALPY, IS_PYPY, IS_RUSTPYTHON, IS_WIN, fs_supports_symlink

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

# the build and CI tooling tests do not depend on the interpreter; the tasks tox environment runs them once
collect_ignore: Final[tuple[str, ...]] = ("tasks",)


def pytest_addoption(parser) -> None:
    parser.addoption("--int", action="store_true", default=False, help="run integration tests")
    parser.addoption("--skip-slow", action="store_true", default=False, help="skip slow tests")
    parser.addoption(
        "--shard",
        type=_parse_shard,
        metavar="K/N",
        help="run the K-th of N disjoint slices of the collected tests",
    )


def _parse_shard(value: str) -> tuple[int, int]:
    index, _, count = value.partition("/")
    if not (index.isdecimal() and count.isdecimal() and 1 <= int(index) <= int(count)):
        msg = f"expected K/N with 1 <= K <= N, got {value!r}"
        raise ArgumentTypeError(msg)
    return int(index), int(count)


def pytest_configure(config) -> None:
    # Ensure randomly is called before we re-order
    manager = config.pluginmanager

    order = manager.hook.pytest_collection_modifyitems.get_hookimpls()
    if (dest := next((i for i, p in enumerate(order) if p.plugin is manager.getplugin("randomly")), None)) is not None:
        from_pos = next(i for i, p in enumerate(order) if p.plugin is manager.getplugin(__file__))
        temp = order[dest]
        order[dest] = order[from_pos]
        order[from_pos] = temp


def pytest_collection_modifyitems(config, items) -> None:
    if shard := config.getoption("--shard"):
        index, count = shard
        # pytest-randomly shuffles each process differently, so slice the sorted IDs to agree across shards
        selected = set(sorted(item.nodeid for item in items)[index - 1 :: count])
        config.hook.pytest_deselected(items=[item for item in items if item.nodeid not in selected])
        items[:] = [item for item in items if item.nodeid in selected]
    int_location = os.path.join("tests", "integration", "").rstrip()
    if len(items) == 1:
        return

    items.sort(
        key=lambda item: 2 if item.location[0].startswith(int_location) else (1 if "slow" in item.keywords else 0)
    )

    if not config.getoption("--int"):
        for item in items:
            if item.location[0].startswith(int_location):
                item.add_marker(pytest.mark.skip(reason="need --int option to run"))

    if config.getoption("--skip-slow"):
        for item in items:
            if "slow" in [mark.name for mark in item.iter_markers()]:
                item.add_marker(pytest.mark.skip(reason="skipped because --skip-slow was passed"))


@pytest.fixture(scope="session")
def has_symlink_support():
    return fs_supports_symlink()


@pytest.fixture(scope="session")
def link_folder(has_symlink_support):
    if has_symlink_support:
        return os.symlink
    if sys.platform == "win32":
        # on Windows junctions may be used instead
        import _winapi  # ruff:ignore[import-outside-top-level, import-private-name]  # simplint: ignore[private-import-path]  # junction API  # fmt: skip

        return getattr(_winapi, "CreateJunction", None)
    return None


@pytest.fixture(scope="session")
def link_file(has_symlink_support):
    if has_symlink_support:
        return os.symlink
    return None


@pytest.fixture(scope="session")
def link(link_folder, link_file):
    def _link(src, dest):
        clean = dest.unlink
        s_dest = str(dest)
        s_src = str(src)
        if src.is_dir():
            if link_folder:
                link_folder(s_src, s_dest)
            else:
                shutil.copytree(s_src, s_dest)
                clean = partial(shutil.rmtree, str(dest))
        elif link_file:
            link_file(s_src, s_dest)
        else:
            shutil.copy2(s_src, s_dest)
        return clean

    return _link


@pytest.fixture(autouse=True)
def _ensure_logging_stable():
    logger = logging.getLogger()
    logger_level = logger.level
    handlers = list(logger.handlers)
    filelock_logger = logging.getLogger("filelock")
    fl_level = filelock_logger.level
    yield
    filelock_logger.setLevel(fl_level)
    for handler in logger.handlers:
        logger.removeHandler(handler)
    for handler in handlers:
        logger.addHandler(handler)
    logger.setLevel(logger_level)


@pytest.fixture(autouse=True)
def _check_cwd_not_changed_by_test():
    old = os.getcwd()
    yield
    new = os.getcwd()
    if old != new:
        pytest.fail(f"tests changed cwd: {old!r} => {new!r}")


@pytest.fixture(autouse=True)
def _ensure_py_info_cache_empty(session_app_data):
    PythonInfo.clear_cache(session_app_data)
    yield
    PythonInfo.clear_cache(session_app_data)


@pytest.fixture(autouse=True, scope="session")
def _ignore_global_config(tmp_path_factory):
    filename = str(tmp_path_factory.mktemp("folder") / "virtualenv-test-suite.ini")
    with change_os_environ("VIRTUALENV_CONFIG_FILE", filename):
        yield


@contextmanager
def change_os_environ(key, value):
    env_var = key
    previous = os.environ.get(env_var, None)
    os.environ[env_var] = value
    try:
        yield
    finally:
        if previous is not None:
            os.environ[env_var] = previous


@pytest.fixture(autouse=True)
def _check_os_environ_stable(_ensure_py_info_cache_empty: None) -> Iterator[None]:
    # The first cache clear can set PLAT through distutils.
    old = os.environ.copy()
    # ensure we don't inherit parent env variables
    to_clean = {k for k in os.environ if k.startswith(("VIRTUALENV_", "TOX_")) or "VIRTUAL_ENV" in k}
    cleaned = {k: os.environ[k] for k in os.environ}
    override = {
        "VIRTUALENV_NO_PERIODIC_UPDATE": "1",
        "VIRTUALENV_NO_DOWNLOAD": "1",
    }
    for key, value in override.items():
        os.environ[str(key)] = str(value)
    is_exception = False
    try:
        yield
    except BaseException:
        is_exception = True
        raise
    finally:
        try:
            for key in override:
                del os.environ[str(key)]
            if is_exception is False:
                _assert_environ_stable(old, to_clean)
        finally:
            os.environ.update(cleaned)


def _assert_environ_stable(old: dict[str, str], to_clean: set[str]) -> None:
    new = os.environ
    extra = {k: new[k] for k in set(new) - set(old)}
    miss = {k: old[k] for k in set(old) - set(new) - to_clean}
    diff = {
        f"{k} = {old[k]} vs {new[k]}" for k in set(old) & set(new) if old[k] != new[k] and not k.startswith("PYTEST_")
    }
    if extra or miss or diff:
        msg = "tests changed environ"
        if extra:
            msg += f" extra {extra}"
        if miss:
            msg += f" miss {miss}"
        if diff:
            msg += f" diff {diff}"
        pytest.fail(msg)


_COV_ENV_VAR: Final[str] = "COVERAGE_PROCESS_START"
_COVERAGE_RUN: Final[str | None] = os.environ.get(str(_COV_ENV_VAR))


@pytest.fixture(autouse=True)
def coverage_env(monkeypatch, link, request):
    # Enable coverage report collection on the created virtual environments by injecting the coverage project
    if _COVERAGE_RUN and "_no_coverage" not in request.fixturenames:
        # we inject right after creation, we cannot collect coverage on site.py - used for helper scripts, such as debug
        import virtualenv.run  # ruff:ignore[import-outside-top-level]

        def _session_via_cli(args, options, setup_logging, env=None):
            session = prev_run(args, options, setup_logging, env)
            old_run = session.creator.run

            def create_run():
                result = old_run()
                obj["cov"] = EnableCoverage(link)
                # the coverage hook takes the creator, which the with statement cannot pass
                obj["cov"].__enter__(session.creator)  # ruff:ignore[unnecessary-dunder-call]
                return result

            monkeypatch.setattr(session.creator, "run", create_run)
            return session

        obj = {"cov": None}
        prev_run = virtualenv.run.session_via_cli
        monkeypatch.setattr(virtualenv.run, "session_via_cli", _session_via_cli)

        def finish() -> None:
            cov = obj["cov"]
            obj["cov"] = None
            cov.__exit__(None, None, None)

        yield finish
        if obj["cov"]:
            finish()

    else:

        def finish() -> None:
            pass

        yield finish


# _no_coverage tells coverage_env to disable coverage injection for _no_coverage user.
@pytest.fixture
def _no_coverage() -> None:
    pass


if _COVERAGE_RUN:
    import coverage

    class EnableCoverage:
        _COV_FILE: ClassVar[Path] = Path(coverage.__file__)
        _ROOT_COV_FILES_AND_FOLDERS: ClassVar[list[Path]] = [
            i for i in _COV_FILE.parents[1].iterdir() if i.name.startswith("coverage")
        ]

        def __init__(self, link) -> None:
            self.link = link
            self.targets = []

        # the coverage hook takes the creator, unlike the context manager protocol
        def __enter__(self, creator):  # ruff:ignore[unexpected-special-method-signature]
            site_packages = creator.purelib
            for entry in self._ROOT_COV_FILES_AND_FOLDERS:
                target = site_packages / entry.name
                if not target.exists():
                    self.targets.append((target, self.link(entry, target)))
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            for target, clean in self.targets:
                if target.exists():
                    clean()
            assert self._COV_FILE.exists()


@pytest.fixture(scope="session")
def is_inside_ci():  # simplint: ignore[unused-fixture]  # used by activation tests
    return bool(os.environ.get("CI_RUN"))


@pytest.fixture(scope="session")
def special_char_name():
    # __VIRTUAL_NAME__ is a template placeholder, and must stay data when the path embeds it; [1] is a wildcard pattern
    # in PowerShell paths
    base = "'\";&&e-$ !%`|>__VIRTUAL_NAME__[1]èрт🚒♞中片-j"
    if IS_WIN:
        # NTFS path components cannot contain any of these, regardless of where they sit in the string
        for reserved in '<>:"/\\|?*;':
            base = base.replace(reserved, "")
    # workaround for pypy3 https://bitbucket.org/pypy/pypy/issues/3147/venv-non-ascii-support-windows
    encoding = "ascii" if IS_WIN else sys.getfilesystemencoding()
    # let's not include characters that the file system cannot encode)
    result = ""
    for char in base:
        try:
            if char == char.encode(encoding, errors="strict").decode(encoding):
                result += char
        # a ValueError marks a character the encoding cannot round-trip
        except ValueError:  # ruff:ignore[try-except-in-loop]
            continue
    assert result
    return result


@pytest.fixture
def special_name_dir(tmp_path, special_char_name):
    return Path(str(tmp_path)) / special_char_name


@pytest.fixture(scope="session")
def current_creators(session_app_data):
    # deferred so importing conftest does not load the CLI plugins
    from virtualenv.run.plugin.creators import CreatorSelector  # ruff:ignore[import-outside-top-level]

    return CreatorSelector.for_interpreter(PythonInfo.current_system(session_app_data))


@pytest.fixture(scope="session")
def current_fastest(current_creators):
    return "builtin" if "builtin" in current_creators.key_to_class else next(iter(current_creators.key_to_class))


@pytest.fixture(scope="session")
def session_app_data(tmp_path_factory):
    app_data = AppDataDiskFolder(folder=str(tmp_path_factory.mktemp("session-app-data")))
    with change_env_var("VIRTUALENV_OVERRIDE_APP_DATA", str(app_data.lock.path)):
        yield app_data


@contextmanager
def change_env_var(key, value):
    already_set = key in os.environ
    prev_value = os.environ.get(key)
    os.environ[key] = value
    try:
        yield
    finally:
        if already_set:
            os.environ[key] = prev_value
        else:
            # restores an unset variable, which only a test that sets a fresh one reaches
            del os.environ[key]  # pragma: no cover


@pytest.fixture
def temp_app_data(monkeypatch, tmp_path):
    app_data = tmp_path / "app-data"
    monkeypatch.setenv("VIRTUALENV_OVERRIDE_APP_DATA", str(app_data))
    return app_data


@pytest.fixture
def read_only_environ() -> Mapping[str, str]:
    # a Mapping with no copy method, which callers of the public API may pass as env
    class ReadOnlyEnviron(abc.Mapping[str, str]):
        def __getitem__(self, key: str) -> str:
            return os.environ[key]

        def __iter__(self) -> Iterator[str]:
            return iter(os.environ)

        def __len__(self) -> int:
            return len(os.environ)

    return ReadOnlyEnviron()


@pytest.fixture
def collect_garbage() -> Callable[[], None]:
    def collect() -> None:
        # interpreters without reference counting free objects only on collection, and PyPy runs the weakref callbacks of
        # what one collection frees only on the next
        gc.collect()
        gc.collect()

    return collect


@pytest.fixture(scope="session")
def for_py_version() -> str:  # simplint: ignore[unused-fixture]  # used by wheel tests
    return f"{sys.version_info.major}.{sys.version_info.minor}"


if IS_PYPY or IS_GRAALPY or IS_RUSTPYTHON:

    @pytest.fixture
    def time_freeze(freezer):  # simplint: ignore[unused-fixture]  # used by wheel and task tests
        return freezer.move_to

else:

    @pytest.fixture
    def time_freeze(time_machine):  # simplint: ignore[unused-fixture]  # used by wheel and task tests
        return lambda moment: time_machine.move_to(moment, tick=False)
