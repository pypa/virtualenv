Accept read-only ``Mapping[str, str]`` values for ``env`` in ``cli_run``, ``session_via_cli``, and the other CLI entry
points, and copy ``env`` via ``dict(env)`` instead of ``env.copy()`` so custom ``Mapping`` implementations do not raise
``AttributeError``.
