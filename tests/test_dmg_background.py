"""The .dmg window's background (packaging/make_dmg.py) is drawn at the right sizes for normal and
Retina screens, with room below for Finder's shorter title bar on older macOS."""

import os
import pathlib
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtGui")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "packaging"))

import make_dmg  # noqa: E402


@pytest.mark.parametrize("scale", [1, 2])
def test_background_sizes(scale):
    _app, family = make_dmg._app()
    image = make_dmg.render_background(scale, "9.9.9", family)
    assert (image.width(), image.height()) == (make_dmg.WIDTH * scale, (make_dmg.HEIGHT + make_dmg.SPARE) * scale)


def test_the_arrow_fits_between_the_icons():
    left_icon_right = make_dmg.APP_AT[0] + make_dmg.ICON_SIZE / 2
    right_icon_left = make_dmg.APPLICATIONS_AT[0] - make_dmg.ICON_SIZE / 2
    assert right_icon_left - left_icon_right > 100  # room for the arrow with a gap on each side
    assert make_dmg.APP_AT[1] == make_dmg.APPLICATIONS_AT[1]
