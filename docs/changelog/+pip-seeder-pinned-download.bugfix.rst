Download a pinned seed version that is not available locally under ``--seeder pip``, as the default seeder does.
``virtualenv --seeder pip --pip 24.0`` used to stop with ``could not get wheel for distribution pip`` unless you also
passed ``--download``.
