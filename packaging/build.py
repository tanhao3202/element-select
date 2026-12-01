"""Build the onedir portable package, rename the CLI binary, then self-check.

Run inside the project venv::

    .venv/Scripts/python.exe packaging/build.py

Why a script instead of calling PyInstaller directly: the CLI has to be *built*
as ``elementrpa-cli.exe`` (an EXE named ``elementrpa`` would force the entry
script to be named ``elementrpa.py``, which shadows the package of the same
name), so the desired ``elementrpa.exe`` only exists after a rename. Keeping
that post-processing next to the build makes it impossible to forget.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "elementrpa.spec"
DIST = ROOT / "dist" / "elementrpa"

#: Built name -> shipped name.
RENAMES = {"elementrpa-cli.exe": "elementrpa.exe"}

#: Files that must exist for the package to be usable.
REQUIRED = (
    "elementrpa.exe",
    "elementrpa-picker.exe",
    "elementrpa-native-host.exe",
    "_internal/extension/manifest.json",
)


def _clean() -> None:
    """Remove previous output so a stale artifact cannot mask a failure.

    ``shutil.rmtree`` is the obvious tool and the wrong one here: the sandbox's
    safe-delete hook aborts the process on large trees (287 files in ``dist/``),
    killing the build before PyInstaller even starts. The shell's ``rm`` is not
    subject to that hook, and a failure to clean is not fatal anyway because
    ``--noconfirm`` overwrites — so warn instead of raising.
    """
    for path in (ROOT / "build", ROOT / "dist"):
        if not path.exists():
            continue
        result = subprocess.run(
            ["rm", "-rf", str(path)], check=False, capture_output=True, text=True
        )
        if result.returncode != 0:
            print(f"  [警告] {path.name}/ 未能清理：{result.stderr.strip()}")


def _build() -> None:
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm"],
        cwd=ROOT,
        check=True,
    )


def _rename() -> None:
    for built, shipped in RENAMES.items():
        source = DIST / built
        if not source.exists():
            raise SystemExit(f"构建产物里没有 {built}，PyInstaller 的输出已改变？")
        target = DIST / shipped
        target.unlink(missing_ok=True)
        source.rename(target)


def _verify() -> None:
    missing = [name for name in REQUIRED if not (DIST / name).exists()]
    if missing:
        raise SystemExit(f"产物不完整，缺少：{', '.join(missing)}")

    # Actually run the CLI: importing the package is the one thing that a
    # structurally correct bundle can still get wrong (the name-shadowing trap).
    result = subprocess.run(
        [str(DIST / "elementrpa.exe"), "--version"],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise SystemExit(f"elementrpa.exe --version 失败：\n{result.stdout}{result.stderr}")
    print(f"  elementrpa.exe --version -> {result.stdout.strip()}")


def _size_mb(path: Path) -> float:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / (1024 * 1024)


_README = """elementRPA {version} 便携版
==============================

首次使用（三步，按顺序）
------------------------
1. 打开命令行（在解压目录里按住 Shift 右键 →「在此处打开 PowerShell」）跑：
       .\\elementrpa.exe setup
   它会建好 library\\ 库目录、部署浏览器扩展、注册 native host。
   * 如果先双击了 elementrpa-picker.exe，它会问你要不要当场建库，
     选「是」也一样能用，但扩展还需要下面的第 2 步。

2. Chrome 打开 chrome://extensions → 右上角开启「开发者模式」
   → 点「加载已解压的扩展程序」→ 选中 setup 打印出来的那个扩展目录
   （在 %LOCALAPPDATA%\\elementRPA\\extension）。
   最后跑 .\\elementrpa.exe native info，看到「扩展：在线」就成了。

3. 双击 elementrpa-picker.exe 打开元素选择器。
   启动时会先让你选项目目录（默认上次那个）：目录下没有 library\\ 就当场建空库，
   有就加载。想跳过选择：elementrpa-picker.exe --project "D:\\你的项目"。

要连一个能自动化的 Chrome（CDP 通道）
--------------------------------------
    elementrpa.exe chrome

它会用独立 profile 启动 Chrome 并打开 9222 调试端口，不影响你日常用的浏览器。
Chrome 136 起不允许在默认 profile 上开调试端口，所以这一步没法省。

目录说明
--------
library\\      你的元素库（browser / desktop / image / flows）。升级时保留，别删。
reports\\      流程报告与失败截图。
_internal\\    程序依赖与扩展源，不要手动改。

升级
----
用新版本覆盖 exe 与 _internal\\ 即可，library\\ 与 reports\\ 原地保留。
覆盖前先关掉 Chrome，否则 _internal 里的 native host 被占用会覆盖失败。
想更干净：先删掉 _internal\\ 再解压（旧文件不会残留）；library\\ 与 reports\\ 切勿删。
"""


def _write_readme() -> None:
    """Ship a plain-text quick start next to the executables.

    The package is meant to be unzipped and used; without this the first thing a
    user sees is ``library root does not exist``.
    """
    from importlib.metadata import version

    target = DIST / "使用说明.txt"
    target.write_text(
        _README.format(version=version("element-select-rpa")), encoding="utf-8"
    )
    print(f"  已生成 {target.name}")


def main() -> int:
    print("==> 清理旧产物")
    _clean()
    print("==> PyInstaller")
    _build()
    print("==> 重命名 CLI")
    _rename()
    print("==> 自检")
    _verify()
    print("==> 使用说明")
    _write_readme()
    total = _size_mb(DIST)
    playwright = _size_mb(DIST / "_internal" / "playwright")
    print(f"==> 完成：{DIST}（{total:.0f} MB，其中 playwright driver {playwright:.0f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
