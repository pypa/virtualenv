Respect ``--read-only-app-data`` even when the cache directory is writable. virtualenv refuses to download wheels, build
missing wheel images or extract missing zipapp files. It leaves stale interpreter records in place and requires
``python-discovery`` 1.9.2 or later to query the interpreter again.
