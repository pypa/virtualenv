Start the seeded ``pip`` scripts on macOS when the environment path contains ``#``, as in a folder named ``C#``. The
macOS kernel ends the interpreter path in a script's first line at that character, so an activated environment could run
the next ``pip`` on ``PATH`` instead. Scripts that pip installs later still fail to start from such a path.
