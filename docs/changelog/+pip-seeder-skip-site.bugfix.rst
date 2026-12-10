The ``pip`` seeder no longer runs the ``.pth`` files and ``sitecustomize`` module already in a destination reused
without ``--clear``; pip now installs the seed packages with ``site`` turned off.
