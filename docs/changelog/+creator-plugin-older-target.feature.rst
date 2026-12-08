Creator plugins can now create environments for interpreters older than Python 3.10: virtualenv asks them before
refusing such an interpreter, which it did outright since 21.16.0. virtualenv's own creators and seeder still require
Python 3.10.
