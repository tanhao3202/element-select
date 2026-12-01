"""PyInstaller entry for the CLI — built as ``elementrpa-cli.exe``, renamed to
``elementrpa.exe`` by ``packaging/build.py`` after the build.

Why the indirection: PyInstaller registers an entry script under its *file name*
and then picks the entry point by matching that name against the EXE name. A
script literally named ``elementrpa.py`` therefore shadows the ``elementrpa``
package, and ``from elementrpa.cli import app`` resolves to the script itself
(``ModuleNotFoundError: No module named 'elementrpa'`` at startup). Naming the
script after a non-conflicting EXE and renaming the binary afterwards sidesteps
it — the bootloader looks the script up by baked-in name, not by the file name
of the executable, so the rename is free.

The other two entries (``elementrpa-picker`` / ``elementrpa-native-host``) do
not collide because neither name is a valid import path.
"""

from elementrpa.cli import app

if __name__ == "__main__":
    app()
