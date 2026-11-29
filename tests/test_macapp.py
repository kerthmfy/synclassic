import os
import plistlib

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtGui")


def test_install_app_makes_a_complete_bundle(tmp_path):
    from synclassic.cli import main

    assert main(["install-app", "--dest", str(tmp_path)]) == 0
    app = tmp_path / "Synclassic.app" / "Contents"
    info = plistlib.loads((app / "Info.plist").read_bytes())
    assert info["CFBundleName"] == "Synclassic" and info["CFBundleExecutable"] == "Synclassic"
    assert (app / "Resources" / info["CFBundleIconFile"]).is_file()
    launcher = app / "MacOS" / "Synclassic"
    assert os.access(launcher, os.X_OK)
    script = launcher.read_text()
    assert "/opt/homebrew/bin" in script and "-m synclassic.gui.app" in script and "Synclassic.log" in script


def test_icon_renders_at_every_size():
    from PySide6.QtGui import QGuiApplication

    from synclassic.gui.icon import render_icon

    _app = QGuiApplication.instance() or QGuiApplication([])
    for size in (16, 32, 128, 512, 1024):
        image = render_icon(size)
        assert image.width() == size and image.pixelColor(size // 2, size // 2).alpha() > 0


def test_icon_is_the_icon_composer_design_inside_the_macos_margin():
    """The app icon is Kerth's exported design (resources/Synclassic.png), drawn inside the macOS
    icon grid's margin so it's the same size as other apps in the Dock (the export itself has no
    margin, so used as-is it would look about 25 % bigger)."""
    from PySide6.QtGui import QGuiApplication, QImage

    from synclassic.gui.icon import ARTWORK, tile_path, render_icon

    _app = QGuiApplication.instance() or QGuiApplication([])
    icon = render_icon(1024)
    art = QImage(str(ARTWORK))
    assert art.width() == 1024
    tile = tile_path(1024.0).boundingRect()
    assert 90 <= tile.left() <= 110 and icon.pixelColor(40, 512).alpha() == 0  # the margin is clear
    for ax, ay in ((430, 350), (650, 660), (512, 950)):  # the screen, the sync badge, the tile
        x = round(tile.left() + ax * tile.width() / 1024)
        y = round(tile.top() + ay * tile.height() / 1024)
        drawn, wanted = icon.pixelColor(x, y), art.pixelColor(ax, ay)
        assert max(abs(drawn.red() - wanted.red()), abs(drawn.green() - wanted.green()),
                   abs(drawn.blue() - wanted.blue())) < 40, (ax, ay, drawn.name(), wanted.name())


def test_glass_icon_is_compiled_when_xcode_is_there(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from synclassic import macapp

    icon = json.loads((macapp.GLASS_ICON / "icon.json").read_text())
    names = {layer["image-name"] for group in icon["groups"] for layer in group["layers"]}
    assert all((macapp.GLASS_ICON / "Assets" / name).is_file() for name in names)

    monkeypatch.setattr(macapp.sys, "platform", "darwin")
    monkeypatch.setattr(macapp.shutil, "which", lambda name: "/usr/bin/" + name)
    seen = []

    def actool(args, **kwargs):
        seen.append(args)
        out = args[args.index("--compile") + 1]
        (macapp.pathlib.Path(out) / "Assets.car").write_bytes(b"car")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    assert macapp._compile_glass_icon(tmp_path, run=actool)
    assert (tmp_path / "Assets.car").read_bytes() == b"car"
    assert seen[0][:2] == ["xcrun", "actool"] and seen[0][seen[0].index("--app-icon") + 1] == "Synclassic"
    assert not macapp._compile_glass_icon(tmp_path, run=lambda a, **k: SimpleNamespace(returncode=1))
