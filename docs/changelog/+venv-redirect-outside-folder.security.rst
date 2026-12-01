With ``--venv-redirect``, an existing ``.venv`` redirect holding an absolute path, a drive, a network share such as
``\\host\share`` or a ``..`` component is now kept without looking up its target. A checkout could ship such a redirect,
and on Windows looking up a file on a network share signs in to that host as the current user.
