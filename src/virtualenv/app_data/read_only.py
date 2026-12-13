from __future__ import annotations

__lazy_modules__ = ["virtualenv.util.lock"]

import os.path
from contextlib import contextmanager
from typing import TYPE_CHECKING

from virtualenv.util.lock import NoOpFileLock

from .via_disk_folder import AppDataDiskFolder, PyInfoStoreDisk

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path
    from typing import NoReturn


class ReadOnlyAppData(AppDataDiskFolder):
    """App data folder that is only read, for folders the user cannot write to.

    :param folder: the existing folder to read from

    :raises RuntimeError: when the folder does not exist

    :var can_update: always ``False``, the data cannot be updated
    :var read_only: always ``True``, writes to the folder are refused
    :var lock: the lock that never locks, since nothing is written

    """

    can_update = False
    read_only = True

    def __init__(self, folder: str) -> None:
        if not os.path.isdir(folder):
            msg = f"read-only app data directory {folder} does not exist"
            raise RuntimeError(msg)
        super().__init__(folder)
        self.lock = NoOpFileLock(folder)

    @property
    def house(self) -> NoReturn:
        """Refuse to provide a writable wheel house, since the folder is read-only.

        :raises RuntimeError: always

        """
        msg = "read-only app data does not support writing to the wheel house"
        raise RuntimeError(msg)

    def reset(self) -> None:
        """Refuse to reset, since the folder is read-only.

        :raises RuntimeError: always

        """
        msg = "read-only app data does not support reset"
        raise RuntimeError(msg)

    @contextmanager
    def extract(self, path: Path, to_folder: Path | Callable[[], Path] | None) -> Generator[Path]:
        """Return a previously extracted file without writing to the read-only folder.

        :param path: the file to locate
        :param to_folder: the folder holding the extracted file (or a callable returning it), ``None`` for the default
            ``unzip`` folder

        :raises RuntimeError: when the extracted file does not exist

        :yields: the path of the extracted file

        """
        dest = self._extract_root(to_folder).path / path.name
        if not dest.exists():
            msg = f"read-only app data does not contain extracted file {dest}"
            raise RuntimeError(msg)
        yield dest

    def py_info_clear(self) -> None:
        """Refuse to clear the python info, since the folder is read-only.

        :raises NotImplementedError: always

        """
        raise NotImplementedError

    def py_info(self, path: Path) -> _PyInfoStoreDiskReadOnly:
        """Return a read-only store for the python info of the path.

        :param path: the interpreter path the info is for

        :returns: the read-only python info store

        """
        return _PyInfoStoreDiskReadOnly(self.py_info_at, path)

    def embed_update_log(self, distribution: str, for_py_version: str) -> NoReturn:
        """Refuse to provide an embed update log, since it is not kept for read-only folders.

        :param distribution: the distribution name
        :param for_py_version: the Python version

        :raises NotImplementedError: always

        """
        msg = "read-only app data does not keep an embed update log"
        raise NotImplementedError(msg)


class _PyInfoStoreDiskReadOnly(PyInfoStoreDisk):
    # a read-only store always refuses the write, so the content is unused
    def write(self, content: str) -> NoReturn:  # ruff:ignore[unused-method-argument]
        msg = "read-only app data python info cannot be updated"
        raise RuntimeError(msg)

    def remove(self) -> NoReturn:
        msg = "read-only app data python info cannot be removed"
        raise PermissionError(msg)


__all__ = [
    "ReadOnlyAppData",
]
