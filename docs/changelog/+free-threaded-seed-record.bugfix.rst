List free-threaded bytecode (``cpython-313t``) in copied seed packages' ``RECORD`` files, and keep seed images per
bytecode tag so regular and free-threaded builds of one Python version no longer share an image. Repopulate
read-only app-data caches before copying seed packages with this version.
