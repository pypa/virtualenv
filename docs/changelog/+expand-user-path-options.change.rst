A leading ``~`` in ``--app-data`` and ``--extra-search-dir`` now expands to your home directory, including in
``virtualenv.ini`` and environment variables. Use ``./~/cache`` for a literal ``~`` directory. ``--reset-app-data``
refuses to delete your home directory or any of its parents.
