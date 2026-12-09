Allow passing a ``Path`` directly (in addition to a ``Callable[[], Path]``) as ``to_folder`` in ``AppData.extract``
and ``AppData.ensure_extracted``, matching the type annotations and avoiding a ``TypeError``.
