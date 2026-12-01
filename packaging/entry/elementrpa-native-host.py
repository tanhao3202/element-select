"""PyInstaller entry for ``elementrpa-native-host.exe``.

Chrome starts this process and talks to it over stdin/stdout using 4-byte
length-prefixed frames, so it **must** stay a console executable — a windowed
build has no ``sys.stdout`` and the very first frame write would crash. The
console window itself is hidden by ``hide_console`` in the spec, otherwise the
user sees a black box flash every time the extension reconnects.
"""

from elementrpa.native.host import main

if __name__ == "__main__":
    raise SystemExit(main())
