``app_data`` and ``extra_search_dir`` in the configuration file, and the ``VIRTUALENV_APP_DATA``,
``VIRTUALENV_OVERRIDE_APP_DATA`` and ``VIRTUALENV_EXTRA_SEARCH_DIR`` environment variables, now expand a leading ``~``
to the home folder. A configured ``~/cache`` used to create a folder named ``~`` in the working directory, and a
configured ``~/wheels`` search folder was skipped.
