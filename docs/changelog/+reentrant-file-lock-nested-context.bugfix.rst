Nested ``with`` blocks can reuse the same ``ReentrantFileLock``. Exiting the outer block now releases the folder lock
instead of raising ``AttributeError``.
