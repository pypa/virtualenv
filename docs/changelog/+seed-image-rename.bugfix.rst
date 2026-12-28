Retry the rename of a freshly built seed wheel image into place on Windows while another process, such as an antivirus
scanner, holds a file inside it open, instead of failing the environment creation with ``PermissionError``.
:issue:`3858`
