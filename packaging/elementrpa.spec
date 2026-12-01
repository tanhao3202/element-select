# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the onedir portable package (DESIGN.md §21).

One ``Analysis``, three executables: they share ``_internal/`` so the bundle
does not carry three copies of opencv and the playwright driver.

Resulting layout in ``dist/elementrpa/``::

    elementrpa.exe               CLI (console)
    elementrpa-picker.exe        element picker (windowed, no console)
    elementrpa-native-host.exe   Chrome native messaging host (console, hidden)
    _internal/                   dependencies
    _internal/extension/         extension sources, read by ``native install``
    library/                     user data, NOT part of the bundle

``library/`` deliberately lives beside the executables instead of inside
``_internal/``: an upgrade replaces program files only, so the user's element
library survives it (``paths.data_root`` vs ``paths.bundle_root``).
"""

from importlib.metadata import version as _pkg_version
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).parent
ENTRY = ROOT / "packaging" / "entry"

datas = []
binaries = []
hiddenimports = []

# Playwright ships its driver as ``node.exe`` plus a JS package — not importable
# modules, so no hook can find it. Without this the browser driver fails at
# first use with "Executable doesn't exist". It is by far the largest item in
# the build (~110 MB raw); the browsers themselves are not bundled because we
# only ever *attach* to a Chrome the user already has.
pw_datas, pw_binaries, pw_hidden = collect_all("playwright")
datas += pw_datas
binaries += pw_binaries
hiddenimports += pw_hidden

# ``__version__`` comes from importlib.metadata. A frozen build has no dist-info
# unless it is copied in, and then ``--version`` reports 0.0.0+unknown.
datas += copy_metadata("element-select-rpa")

# ...but dist-info keys off a version-bearing **directory name**, and a portable
# upgrade overwrites files without deleting anything, so a 0.7.0 payload dropped
# over a 0.6.0 install leaves both directories and metadata may still report
# 0.6.0. This fixed-name marker is overwritten in place instead, and
# ``elementrpa._resolve_version`` prefers it. Found by the upgrade rehearsal,
# not by any unit test.
_version_marker = ROOT / "build" / "_version.txt"
_version_marker.parent.mkdir(parents=True, exist_ok=True)
_version_marker.write_text(_pkg_version("element-select-rpa"), encoding="utf-8")
datas += [(str(_version_marker), "elementrpa")]

def _extension_datas() -> list[tuple[str, str]]:
    """Collect the extension as ``(src_file, dest_dir)`` pairs for ``datas``.

    Walks recursively so a future ``extension/icons/`` is picked up, but skips
    the Python helpers and docs that live in the source tree — Chrome has no use
    for them and a stray ``.py`` in a loaded extension looks like a mistake.
    """
    ext_src = ROOT / "extension"
    pairs: list[tuple[str, str]] = []
    for path in sorted(ext_src.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in {".py", ".md"} or "__pycache__" in path.parts:
            continue
        rel_parent = path.parent.relative_to(ext_src)
        dest = "extension" if rel_parent == Path(".") else str(Path("extension") / rel_parent)
        pairs.append((str(path), dest))
    return pairs


# Extension sources travel with the program so ``native install`` has something
# to deploy.
datas += _extension_datas()

hiddenimports += [
    # Driver modules are imported inside functions in the CLI; listing them
    # explicitly keeps them in the graph even if static analysis gives up on a
    # branch.
    "elementrpa.drivers.browser",
    "elementrpa.drivers.desktop",
    "elementrpa.drivers.extension",
    "elementrpa.drivers.image",
    "elementrpa.picker.app",
    "elementrpa.picker.desk_pick",
    "elementrpa.picker.screen_pick",
]

# Development-only dependencies. pytest in particular drags in a lot of import
# time for something the packaged product never runs.
excludes = ["pytest", "_pytest", "ruff", "tkinter.test"]

a = Analysis(
    [
        str(ENTRY / "elementrpa-cli.py"),
        str(ENTRY / "elementrpa-picker.py"),
        str(ENTRY / "elementrpa-native-host.py"),
    ],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)


def _entry_scripts(name: str) -> list[tuple[str, str, str]]:
    """This executable's entry script, preceded by the runtime hooks.

    Two traps live here, both found the hard way:

    1. Passing ``a.scripts`` wholesale puts *all three* entry points into every
       PKG, and the bootloader runs whichever comes first — so
       ``elementrpa-picker.exe`` started the CLI and printed Typer's
       "Missing command" instead of opening a window.
    2. ``a.scripts`` also carries the ``pyi_rth_*`` runtime hooks. Filtering by
       name alone drops them, which is how the GUI lost ``TCL_LIBRARY`` and
       died with "Can't find a usable init.tcl" — the Tcl data was bundled, but
       nothing pointed the interpreter at it.

    So: keep every hook, then exactly one entry script.
    """
    hooks = [entry for entry in a.scripts if entry[0].startswith("pyi_rth_")]
    picked = [entry for entry in a.scripts if entry[0] == name]
    if not picked:
        raise SystemExit(f"Analysis 里找不到入口脚本 {name}")
    return hooks + picked

exe_cli = EXE(
    pyz,
    _entry_scripts("elementrpa-cli"),
    [],
    exclude_binaries=True,
    # Built as elementrpa-cli.exe — see the entry script's docstring for why the
    # CLI cannot be named plain ``elementrpa``; build.py renames it afterwards.
    name="elementrpa-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

exe_picker = EXE(
    pyz,
    _entry_scripts("elementrpa-picker"),
    [],
    exclude_binaries=True,
    name="elementrpa-picker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

exe_host = EXE(
    pyz,
    _entry_scripts("elementrpa-native-host"),
    [],
    exclude_binaries=True,
    name="elementrpa-native-host",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    # Chrome relaunches the host whenever the service worker reconnects; without
    # this the user sees a console window flash each time.
    hide_console="hide-early",
)

coll = COLLECT(
    exe_cli,
    exe_picker,
    exe_host,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="elementrpa",
)
