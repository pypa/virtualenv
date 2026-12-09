from __future__ import annotations

__lazy_modules__ = [
    "tempfile",
    "virtualenv.util.path",
    "weakref",
]

import logging
import os
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Final
from weakref import finalize

from virtualenv.util.path import safe_delete_read_only

from .via_disk_folder import AppDataDiskFolder

if TYPE_CHECKING:
    from pathlib import Path
    from typing import NoReturn

LOGGER: Final[logging.Logger] = logging.getLogger(__name__)  # simplint: ignore[module-variable-prefix]  # existing name


class TempAppData(AppDataDiskFolder):
    """Temporary app data folder, created on start and removed on close, when no longer used, or at exit.

    :var transient: always ``True``, the data is removed on close
    :var can_update: always ``False``, the data is empty to start with

    """

    transient = True
    can_update = False

    def __init__(self) -> None:
        super().__init__(folder=mkdtemp())
        # option parsing can replace this store or fail before a session owns it, so the folder goes with the lock that
        # the store and its per-index copies share
        self._remove = finalize(self.lock, _remove_folder, self.lock.path, os.getpid())
        LOGGER.debug("created temporary app data folder %s", self.lock.path)

    def reset(self) -> None:
        """This is a temporary folder, is already empty to start with."""

    def close(self) -> None:
        """Remove the temporary folder."""
        LOGGER.debug("remove temporary app data folder %s", self.lock.path)
        self._remove()

    def embed_update_log(self, distribution: str, for_py_version: str) -> NoReturn:
        """Refuse to provide an embed update log, since it is not kept for temporary folders.

        :param distribution: the distribution name
        :param for_py_version: the Python version

        :raises NotImplementedError: always

        """
        raise NotImplementedError


def _remove_folder(folder: Path, owner: int) -> None:
    # a forked child inherits the finalizer, and its exit must not remove the parent's folder
    if os.getpid() == owner:
        # logging at interpreter exit can hit a closed handler stream, so this stays silent
        safe_delete_read_only(folder)


__all__ = [
    "TempAppData",
]
