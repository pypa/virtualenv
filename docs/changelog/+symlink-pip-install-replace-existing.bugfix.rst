Use ``virtualenv.util.path.symlink`` in ``SymlinkPipInstall._sync`` so re-seeding with ``--symlink-app-data`` cleanly
replaces dangling symlinks or leftover entries instead of failing with ``FileExistsError``.
