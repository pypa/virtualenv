Fix the public helper ``virtualenv.info.fs_path_id`` for code that imports it: it now case-folds paths on
case-insensitive file systems instead of case-sensitive ones. virtualenv itself no longer calls it.
