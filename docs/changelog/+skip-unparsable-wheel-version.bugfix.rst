Skip a ``.whl`` file whose file name version is not a valid PEP 440 version, such as ``pip-latest-py3-none-any.whl`` in
an ``--extra-search-dir``, instead of failing seeding with ``InvalidVersion``.
