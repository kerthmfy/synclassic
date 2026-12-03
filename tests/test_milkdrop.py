"""MilkDrop in the visualizer: the page's files, the sound it's fed, and falling back to the bars.
(The drawing itself needs a GPU, so it's checked by hand in the real app, not here.)"""

import base64
import re
import time

import pytest

from synclassic import config, spectrum
from synclassic.gui.milkdrop import PAGE
from tests.conftest import make_audio


def test_the_page_and_everything_it_loads_are_there():
    html = PAGE.read_text()
    scripts = re.findall(r'<script src="([^"]+)"', html)
    assert len(scripts) == 4
    for name in scripts + ["LICENSE-butterchurn.txt", "LICENSE-butterchurn-presets.txt"]:
        assert (PAGE.parent / name).is_file(), name
    for function in ("function feed(", "function pause(", "function show(", "milkdropStatus"):
        assert function in html


def test_the_sound_at_a_moment_of_the_song(tmp_path):
    wave = spectrum.decode_wave(make_audio(tmp_path / "tone.m4a", seconds=1))
    assert wave.rate == 44100 and 40_000 < len(wave.samples) < 50_000
    start = wave.window(0)
    assert start == b"\x80" * 1024  # before the song: silence
    middle = wave.window(500)
    assert len(middle) == 1024 and max(middle) - min(middle) > 20  # a 440 Hz tone (ffmpeg makes it at 1/8 volume)
    assert wave.window(10_000) == b"\x80" * 1024  # after it ends
    edge = wave.window(10)  # 441 samples in: the rest of the window is silence before it
    assert len(edge) == 1024 and edge[:500] == b"\x80" * 500


@pytest.fixture
def app():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_milkdrop_in_the_window_and_back_to_the_bars(app, monkeypatch, tmp_path):
    from synclassic.gui import milkdrop
    from synclassic.gui.main_window import MainWindow
    from synclassic.gui.player import PlayItem

    started = []
    monkeypatch.setattr(milkdrop.MilkdropView, "start", lambda self: started.append(True))  # no GPU in tests
    settings = config.load_settings()
    settings.visualizer = "milkdrop"
    config.save_settings(settings)
    song = make_audio(tmp_path / "song.m4a", seconds=2)
    window = MainWindow()
    try:
        item = PlayItem(path=song, title="Song", artist="Artist", length_ms=2000)
        monkeypatch.setattr(type(window.player), "current", property(lambda self: item))
        panel = window.now_playing
        window.visualizer_action.trigger()
        assert panel.pages.currentWidget() is panel.milkdrop and started
        deadline = time.monotonic() + 10
        while panel.milkdrop.wave is None and time.monotonic() < deadline:
            app.processEvents()
        assert panel.milkdrop.wave is not None and panel.milkdrop.title == "Artist - Song"

        # What the page is sent: the sound at the playing position.
        sent = []
        panel.milkdrop.ready = True
        panel.milkdrop.page = type("Page", (), {"runJavaScript": lambda self, js, *a: sent.append(js)})()
        panel.clock.set(500)
        panel.clock.set_playing(True)
        panel.milkdrop.tick()
        (feed,) = [js for js in sent if js.startswith("feed(")]
        sound = base64.b64decode(feed[6:-2])
        assert len(sound) == 1024 and max(sound) - min(sound) > 20

        # No WebGL 2 here: the bars instead, saying why.
        panel.milkdrop.unsupported.emit("MilkDrop needs WebGL 2, which isn't available here.")
        assert panel.pages.currentWidget() is panel.visualizer and "WebGL" in panel.milkdrop_failed
        deadline = time.monotonic() + 10
        while panel.visualizer.spectrum is None and time.monotonic() < deadline:
            app.processEvents()
        assert panel.visualizer.spectrum is not None  # the bars for the song that's playing, straight away

        window.set_visualizer_style("bars")
        assert config.load_settings().visualizer == "bars" and window.visualizer_styles["bars"].isChecked()
    finally:
        window.close()


def test_every_resource_file_goes_into_the_app():
    """The app build only includes resource files that pyproject.toml's package-data lists."""
    import fnmatch
    import pathlib
    import tomllib

    root = pathlib.Path(__file__).resolve().parents[1]
    patterns = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["synclassic.gui"]
    gui = root / "src" / "synclassic" / "gui"
    missing = [str(f.relative_to(gui)) for f in (gui / "resources").rglob("*")
               if f.is_file() and f.name != ".DS_Store"
               and not any(fnmatch.fnmatch(str(f.relative_to(gui)), pattern) for pattern in patterns)]
    assert missing == []


def test_milkdrop_is_calm_and_light():
    """Calm presets ship, the preset crossfade is gone, and the render buffer is capped."""
    import json
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    res = root / "src" / "synclassic" / "gui" / "resources" / "milkdrop"
    page = (res / "index.html").read_text(encoding="utf-8")

    assert "launchSongTitleAnim" in page  # the song name animates in, then blends away
    assert '<div id="song"></div>' not in page
    assert "function song(" in page
    assert "BLEND_S" not in page
    assert "MAX_WIDTH = 1280" in page and "MAX_HEIGHT = 720" in page
    assert "textureRatio: 0.5" in page
    assert "history.slice(-20)" in page
    assert "butterchurnCalmPresets.min.js" in page
    for old in ("butterchurnPresets.min.js", "butterchurnPresetsExtra.min.js",
                "butterchurnPresetsExtra2.min.js", "butterchurnPresetsMD1.min.js"):
        assert old not in page and not (res / old).exists()

    names = json.loads((res / "calm-presets.json").read_text(encoding="utf-8"))
    assert len(names) == 100
    frantic = ("nightmare", "explosion", "chaos", "acid", "toxic", "madness", "hyper")
    assert not [name for name in names if any(word in name.casefold() for word in frantic)]
    for gone in ("Idiot - Star Of Annon", "Idiot - Marphets Surreal Dream (Hypnotic Spiral Mix)",
                 "Milk Artist At our Best - FED - SlowFast Ft AdamFX n Martin - HD CosmoFX"):
        assert gone not in names  # not calm enough for this set
    assert (res / "butterchurnCalmPresets.min.js").exists()

    from synclassic.gui.milkdrop import MilkdropView

    assert hasattr(MilkdropView, "set_song")  # the name/artist stays on screen without animating
    assert "self.milkdrop.set_song" in (root / "src" / "synclassic" / "gui" / "now_playing.py").read_text()


def test_a_hidden_milkdrop_frees_its_page(app):
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QWidget

    from synclassic.gui.milkdrop import MilkdropView
    from synclassic.gui.now_playing import Clock

    view = MilkdropView(Clock())
    view.view, view.page, view.wave = QWidget(), QObject(), spectrum.Wave(b"\x80" * 10)  # as if it had run
    view._layout.addWidget(view.view)
    view.page.runJavaScript = lambda *a: None
    view.stop()
    assert view._close_timer.isActive() and view._close_timer.interval() == 30_000
    view._close_timer.timeout.emit()  # 30 seconds later
    assert view.view is None and view.page is None and view.wave is None and not view.ready


