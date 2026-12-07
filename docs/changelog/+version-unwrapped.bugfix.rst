Print ``virtualenv --version`` on one line with the install path as it is. Since 21.2.1 the line wrapped at the terminal
width, 80 columns when piped, splitting the path and dropping the space at each break, and an install path holding a
``%`` made the command fail with a string formatting error.
