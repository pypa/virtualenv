Resolve macOS framework interpreter binaries from ``interpreter.system_prefix`` instead of ``interpreter.prefix`` so
creating a virtual environment from inside an existing virtual environment on a macOS framework Python finds the host
framework files.
