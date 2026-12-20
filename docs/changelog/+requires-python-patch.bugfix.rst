Compare ``Requires-Python`` with the interpreter's full version. A wheel that needs Python 3.12.1 or later is no longer
skipped on Python 3.12.1, and a wheel that stops before 3.12.1 is no longer seeded on a later patch. This also applies
to a newer wheel already cached by the periodic update. The bundled wheel and the app-data cache stay keyed by
``major.minor``.
