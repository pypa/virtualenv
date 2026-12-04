``Wheel.from_path`` and wheel discovery now skip ``.whl`` files whose filename version is not a valid PEP 440 version,
instead of crashing with ``InvalidVersion`` during unpinned wheel discovery.
