"""Leaving unused Qt out of Synclassic.app (packaging/prune_qt.py): keep what's linked, drop the rest."""

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prune_qt", ROOT / "packaging" / "prune_qt.py")
prune_qt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prune_qt)


def fake_app(tmp_path, links):
    """An app folder whose 'programs' are files ending in .bin; `links` says what each links to."""
    app = tmp_path / "Synclassic.app"
    lib = app / "Contents" / "Frameworks" / "PySide6" / "Qt" / "lib"
    for name in ("QtCore", "QtGui", "QtWebEngineCore", "QtQuick", "Qt3DCore", "QtCharts"):
        (lib / f"{name}.framework").mkdir(parents=True)
        (lib / f"{name}.framework" / f"{name}.bin").write_bytes(b"x" * 1000)
    helper = lib / "QtWebEngineCore.framework" / "Helpers" / "QtWebEngineProcess.bin"
    helper.parent.mkdir()
    helper.write_bytes(b"x")
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "Synclassic.bin").write_bytes(b"x")
    (app / "Contents" / "Frameworks" / "PySide6" / "QtGui.abi3.bin").write_bytes(b"x")
    qml = app / "Contents" / "Resources" / "PySide6" / "Qt" / "qml" / "QtQuick3D"
    qml.mkdir(parents=True)
    (qml / "plugin.bin").write_bytes(b"x")
    (app / "Contents" / "Resources" / "PySide6" / "Qt" / "translations").mkdir()
    (app / "Contents" / "Resources" / "charts").symlink_to(lib / "QtCharts.framework")

    def qt_links(path):
        return set(links.get(path.name, ()))

    return app, lib, qt_links


def test_only_linked_qt_stays(tmp_path, monkeypatch):
    app, lib, qt_links = fake_app(tmp_path, {
        "Synclassic.bin": ["QtCore"],
        "QtGui.abi3.bin": ["QtGui", "QtWebEngineCore"],
        "QtWebEngineCore.bin": ["QtCore"],
        "QtWebEngineProcess.bin": ["QtQuick"],  # needed only through WebEngine's helper
        "plugin.bin": ["Qt3DCore"],  # a QML module: goes, and doesn't keep 3D alive
    })
    monkeypatch.setattr(prune_qt, "is_macho", lambda p: p.suffix == ".bin" and not p.is_symlink() and p.is_file())
    monkeypatch.setattr(prune_qt, "qt_links", qt_links)
    assert prune_qt.prune(app) == 0
    assert sorted(p.stem for p in lib.glob("*.framework")) == ["QtCore", "QtGui", "QtQuick", "QtWebEngineCore"]
    resources = app / "Contents" / "Resources"
    assert not (resources / "PySide6" / "Qt" / "qml").exists()
    assert not (resources / "PySide6" / "Qt" / "translations").exists()
    assert not (resources / "charts").is_symlink()  # a link into something removed goes too


def test_a_broken_link_stops_the_build(tmp_path, monkeypatch):
    app, lib, qt_links = fake_app(tmp_path, {"Synclassic.bin": ["QtCore", "QtMissing"]})
    monkeypatch.setattr(prune_qt, "is_macho", lambda p: p.suffix == ".bin" and not p.is_symlink() and p.is_file())
    monkeypatch.setattr(prune_qt, "qt_links", qt_links)
    assert prune_qt.prune(app) == 1
