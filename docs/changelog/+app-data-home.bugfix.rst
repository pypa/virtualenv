Keep a leading ``~`` in ``--app-data`` and ``--extra-search-dir`` literal when ``HOME`` (``USERPROFILE`` on Windows) is
empty or relative, instead of resolving it to the filesystem root or the working directory, which ``--reset-app-data``
would then delete.
