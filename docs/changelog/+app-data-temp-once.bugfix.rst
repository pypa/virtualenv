When an ``--app-data`` folder from the command line, ``VIRTUALENV_APP_DATA`` or the configuration file cannot be
created, the run no longer creates a temporary app-data folder for each pass over the options and leaves all but the
last one behind.
