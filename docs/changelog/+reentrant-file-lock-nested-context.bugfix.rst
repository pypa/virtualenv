Track entered locks as a stack in ``ReentrantFileLock`` so nested ``with lock:`` blocks do not raise
``AttributeError`` or leak the ``_LOCK_STORE`` entry, and always release the store reference in ``__exit__``
even if unlocking raises.
