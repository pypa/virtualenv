Creator plugins can again give ``PathRefToDest`` a ``dest`` callable that returns a list of paths: each path gets the
file and its parent folder, where virtualenv raised ``AttributeError`` since 20.0.19.
