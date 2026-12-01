With ``--copies``, the shared ``libpython`` copied into the environment now comes only from below the prefix the
interpreter runs from, falling back to that prefix's ``lib`` folder. The build-time ``LIBDIR`` went stale once a CPython
installation moved, so whoever owned the old path, such as another account's folder below ``/tmp``, could supply the
library the environment's interpreter loads.
