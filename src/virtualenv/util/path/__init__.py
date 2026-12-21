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
        # An empty or relative home must not turn the path into the filesystem root or a folder in the working
        # tree, which --reset-app-data would then delete; keep the literal ~ folder instead, as the config file
        # lookup already does for VIRTUALENV_CONFIG_FILE.
        home = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME")
        if home is not None and not os.path.isabs(home):
            return value
        expanded = os.path.expanduser(value)
        return expanded if os.path.isabs(expanded) else value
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
    "safe_delete",
    "safe_delete_read_only",
    "set_tree",
    "symlink",
    "write_file",
]
