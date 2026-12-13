Refuse writes and deletions when using ``--read-only-app-data`` instead of building missing seed wheel images, creating
wheel house directories, extracting missing zipapp files, or removing cached interpreter metadata on disk. Bump the
``python-discovery`` minimum to ``>=1.9.2`` so stale cached interpreter metadata falls back to uncached discovery
without mutating the cache.
