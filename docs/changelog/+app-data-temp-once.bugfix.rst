An ``--app-data`` folder that cannot be created, given on the command line, in ``VIRTUALENV_APP_DATA`` or in the
configuration file, falls back to one temporary app-data folder that the run removes, instead of also leaving several
others behind in the temporary directory.
