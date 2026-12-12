Allow non-``Describe`` creators (such as ``venv`` and creator plugins) to be instantiated when no built-in describer
matches the target interpreter, instead of failing with ``TypeError: 'NoneType' object is not callable``.
