Seeding with an embedded wheel that has no bundled wheel for the target Python now fails with a clear error instead of
crashing with ``AttributeError: 'NoneType' object has no attribute 'version_tuple'``.
