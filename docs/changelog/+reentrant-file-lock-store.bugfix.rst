Track active users of cached ``ReentrantFileLock`` entries under the store lock instead of acquiring the per-file thread
lock during cleanup, preventing self-deadlocks when a waiting thread re-enters a lock and lock-order deadlocks on
non-blocking lock timeouts, and support nested context manager entry on ``ReentrantFileLock``.
