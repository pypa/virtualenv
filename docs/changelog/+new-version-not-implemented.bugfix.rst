``NewVersion.__eq__`` now returns ``NotImplemented`` for other types and delegates ``!=`` to ``object.__ne__``, allowing reflected equality and inequality comparisons.
