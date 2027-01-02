Uninstall the seed package version already in the environment when recreating it with ``--seeder pip``, as the app-data
seeder does. The old version's metadata and dropped modules stayed behind, so ``pip list`` could report a version that
was not installed. Both seeders now also remove such leftovers from environments that already have them.
