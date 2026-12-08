Accept any ``Mapping[str, str]`` as ``env`` in ``cli_run``, ``session_via_cli`` and the other command line entry points,
so a read-only mapping type checks and one without a ``copy`` method no longer raises ``AttributeError``.
