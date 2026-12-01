With ``--venv-redirect``, an existing ``.venv`` redirect is now kept without looking up its target unless it holds a
single folder name that is not a symlink, the shape virtualenv writes; a path, a drive, a network share such as
``\\host\share`` or ``..`` no longer gets looked up. A checkout could ship such a redirect, and on Windows looking up a
file on a network share signs in to that host as the current user.
