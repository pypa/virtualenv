When the app-data folder cannot be used, a failed run, such as one with an unknown ``--creator`` or a missing ``-p``
interpreter, now removes its temporary app-data folder, and so does a run given ``--app-data`` more than once.
