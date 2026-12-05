Fix deadlocks in the app data lock when one thread waits for a lock another thread is releasing, or when a non-blocking
attempt times out while the holder takes a nested lock.
