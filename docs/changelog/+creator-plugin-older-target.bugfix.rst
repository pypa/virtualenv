Let creator plugins create environments for interpreters older than Python 3.10 again; since 21.16.0 virtualenv refused
such an interpreter before asking them. virtualenv's own creators and seeder still require Python 3.10.
