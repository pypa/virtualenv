Sourcing ``bin/activate`` from zsh keeps a ``--prompt`` value that starts with ``=`` or contains ``:=`` as given.
Before, zsh replaced ``=name`` with the path of the command ``name``, or stopped activation half-way when no command had
that name. With ``setopt magic_equal_subst``, an environment whose path contains ``==name`` now activates.
