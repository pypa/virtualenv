Show the error of the ``venv`` creator, and of the other helper processes virtualenv runs, when their output is not
UTF-8. Python on Windows writes it in the locale code page, so a failed ``--creator venv`` run for a destination such as
``envé`` printed a ``UnicodeDecodeError`` traceback and ``None`` in place of the error.
