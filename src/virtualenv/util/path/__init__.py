from __future__ import annotations

__lazy_modules__ = [
    f"{__spec__.parent}._permission",  # ty: ignore[missing-union-attribute]  # imported modules have a spec
    f"{__spec__.parent}._sync",  # ty: ignore[missing-union-attribute]  # imported modules have a spec
    f"{__spec__.parent}._win",  # ty: ignore[missing-union-attribute]  # imported modules have a spec
]

import os

from ._permission import make_exe, make_tree_read_only, owner_executable_mode, set_tree
from ._sync import (
    copy,
    ensure_dir,
    ensure_within,
    remove_file,
    retry_while_busy,
    safe_delete,
    safe_delete_read_only,
    symlink,
    write_file,
)
from ._win import get_short_path_name


def expand_home(value: str) -> str:
    """Expand only the current user's home so a cache reset cannot target another account through ``~user``.

    :param value: a configured path

    :returns: the expanded path, or the original value when no home is available

    """
    if value == "~" or value.startswith(("~/", f"~{os.sep}")):
        return os.path.expanduser(value)
    return value


__all__ = [
    "copy",
    "ensure_dir",
    "ensure_within",
    "expand_home",
    "get_short_path_name",
    "make_exe",
    "make_tree_read_only",
    "owner_executable_mode",
    "remove_file",
    "retry_while_busy",
    "safe_delete",
    "safe_delete_read_only",
    "set_tree",
    "symlink",
    "write_file",
]
