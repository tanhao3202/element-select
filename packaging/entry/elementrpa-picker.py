"""PyInstaller entry for ``elementrpa-picker.exe`` (GUI subsystem).

Windowed executables have ``sys.stdout``/``sys.stderr`` set to ``None``, so
nothing on this code path may ``print``. The picker reports through Tk widgets
and the status bar, which is why it is safe to build it without a console.
"""

from elementrpa.picker.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
