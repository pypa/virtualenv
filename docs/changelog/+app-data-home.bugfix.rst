Keep ``~`` literal in ``--app-data`` and ``--extra-search-dir`` when ``HOME`` (``USERPROFILE`` on Windows) is empty or
relative. This prevents ``--reset-app-data`` from clearing an unintended cache such as ``/cache`` for ``~/cache``.
