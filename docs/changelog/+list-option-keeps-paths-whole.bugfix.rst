A path set for ``--python`` or ``--try-first-with`` through a ``VIRTUALENV_*`` variable or ``virtualenv.ini`` is no
longer cut at the path separator (``:`` on POSIX, ``;`` on Windows) or at a line boundary other than a newline, such as
U+2028. Two values joined by the path separator now read as one value; put each on its own line or separate them with
commas. The same holds for list options that plugins add with ``ExtendAction``; a plugin option that should split at the
path separator, the way ``PATH`` does, registers with ``PathListAction`` instead. Of the built-in options, only
``--extra-search-dir`` splits at the path separator. A path with a comma still needs one value per line, see the
environment variable section of the usage guide.
