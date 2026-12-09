When the app-data folder cannot be used, a run now removes every temporary app-data folder it creates. Failed runs, such
as an unknown ``--creator`` or a missing ``-p`` interpreter, and runs where the app-data option is read several times
left up to nine such folders in the system temporary directory - by :user:`gaborbernat`.
