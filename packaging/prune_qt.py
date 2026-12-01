"""Remove the parts of Qt that Synclassic.app never uses (run by build_mac_app.sh, before signing).

PyInstaller packs nearly all of PySide6: 3D, charts, QML styles, location and more, about 100 MB
that nothing in the app links to. This keeps every Qt framework that something in the app does
link to (the app, its Python modules, Qt's plugins and WebEngine's helper, and what those need in
turn) and deletes the rest, plus Qt's QML modules and translations (the app is widgets-only and in
English). Then it checks that every program and library left still finds every Qt framework it
links to, and stops the build if one doesn't.

    python packaging/prune_qt.py dist/Synclassic.app
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys

MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf"}
QT_LINK = re.compile(r"@rpath/(Qt\w+?)(?:\.framework/\S*)? \(")


def is_macho(path: pathlib.Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with open(path, "rb") as f:
        return f.read(4) in MACHO_MAGIC


def qt_links(path: pathlib.Path) -> set[str]:
    """The Qt frameworks a program or library links to."""
    out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True, check=True).stdout
    return set(QT_LINK.findall(out))


def machos(folder: pathlib.Path) -> list[pathlib.Path]:
    return [p for p in folder.rglob("*") if is_macho(p)]


def prune(app: pathlib.Path) -> int:
    contents = app / "Contents"
    lib = contents / "Frameworks" / "PySide6" / "Qt" / "lib"
    if not lib.is_dir():
        print("    no Qt frameworks found; nothing to do")
        return 0
    frameworks = {p.stem: p for p in lib.glob("*.framework")}
    qml = [contents / "Frameworks" / "PySide6" / "Qt" / "qml", contents / "Resources" / "PySide6" / "Qt" / "qml"]
    extras = qml + [contents / "Resources" / "PySide6" / "Qt" / "translations"]

    # Everything outside the Qt frameworks (and the QML modules that go anyway) is a starting point.
    skip = [lib, *qml]
    roots = [p for p in machos(contents) if not any(p.is_relative_to(s) for s in skip)]
    needed: set[str] = set()
    todo = set().union(*(qt_links(p) for p in roots))
    while todo:
        name = todo.pop()
        if name in needed or name not in frameworks:
            continue
        needed.add(name)
        for binary in machos(frameworks[name]):  # the framework itself and its helpers
            todo |= qt_links(binary) - needed

    unused = sorted(set(frameworks) - needed)
    size = sum(f.stat().st_size for n in unused for f in frameworks[n].rglob("*") if f.is_file() and not f.is_symlink())
    size += sum(f.stat().st_size for e in extras if e.exists() for f in e.rglob("*") if f.is_file() and not f.is_symlink())
    for name in unused:
        shutil.rmtree(frameworks[name])
    for extra in extras:
        if extra.is_symlink():
            extra.unlink()
        elif extra.exists():
            shutil.rmtree(extra)
    for link in [p for p in contents.rglob("*") if p.is_symlink() and not p.exists()]:
        link.unlink()  # pointed into something removed (codesign refuses broken links)

    # Every program and library left must still find every Qt framework it links to.
    missing = {f"{p.relative_to(app)} needs {n}" for p in machos(contents) for n in qt_links(p) if not (lib / f"{n}.framework").is_dir()}
    if missing:
        print("    ERROR: removing unused Qt parts broke these links:\n      " + "\n      ".join(sorted(missing)))
        return 1
    print(f"    kept {len(needed)} Qt frameworks, removed {len(unused)} unused ones and Qt's QML and "
          f"translations ({size / 2**20:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(prune(pathlib.Path(sys.argv[1])))
