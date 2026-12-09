Fix ``PathRefToDest.run`` raising ``AttributeError`` when ``dest`` returns a list of paths, creating each target's
parent directory before linking or copying.
