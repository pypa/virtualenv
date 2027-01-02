Activating an environment in a csh, fish or xonsh session started from a shell with an active environment no longer
resets ``PATH`` to the value it had before that earlier activation. Bash, csh, fish and xonsh also keep the
``PKG_CONFIG_PATH``, ``PYTHONHOME``, ``TCL_LIBRARY`` and ``TK_LIBRARY`` values set in the new session.
