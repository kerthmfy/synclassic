"""Make Synclassic's .dmg: a window with a drawn background ("Drag Synclassic into
Applications", an arrow between the two icons, and how to open it the first time), the icons in
place, and Synclassic's icon on the disk itself.

    python packaging/make_dmg.py dist/Synclassic.app dist/Synclassic-0.2.0.dmg [build/Synclassic.icns]

dmgbuild writes Finder's window layout straight into the image (no Finder scripting), so it works
the same on a Mac and on GitHub's build machines. The background is drawn here with Qt, at 1x and
2x for Retina screens.
"""

from __future__ import annotations

import os
import pathlib
import sys
import tempfile

WIDTH, HEIGHT = 640, 400  # the window's inside, in points
TITLE_BAR = 32  # Finder counts the title bar in the window's height (32 points on macOS 26)
SPARE = 8  # background below the window's bottom, for older macOS with a shorter title bar
ICON_SIZE = 128
APP_AT = (170, 196)  # icon centres
APPLICATIONS_AT = (470, 196)
FONT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "banner" / "fonts" / "Inter-SemiBold.woff2"


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QFontDatabase, QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])
    family = None
    if FONT.exists():  # the same look everywhere, even on a build machine with few fonts
        ids = QFontDatabase.addApplicationFont(str(FONT))
        families = QFontDatabase.applicationFontFamilies(ids) if ids >= 0 else []
        family = families[0] if families else None
    return app, family


def render_background(scale: int, version: str, family: str | None = None):
    """The window's background, `scale` times the size in points (1 or 2)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen

    image = QImage(WIDTH * scale, (HEIGHT + SPARE) * scale, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    # Soft Aqua window: light at the top, a little darker below, with faint pinstripes.
    gradient = QLinearGradient(0, 0, 0, HEIGHT)
    gradient.setColorAt(0, QColor("#fbfcfd"))
    gradient.setColorAt(1, QColor("#dfe4ea"))
    painter.fillRect(QRectF(0, 0, WIDTH, HEIGHT + SPARE), gradient)
    painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
    for y in range(0, HEIGHT + SPARE, 4):
        painter.drawLine(QPointF(0, y + 0.5), QPointF(WIDTH, y + 0.5))

    def font(pixels: int) -> QFont:
        result = QFont(family) if family else QFont()
        result.setPixelSize(pixels)
        result.setWeight(QFont.Weight.DemiBold)
        return result

    # The instruction, with a soft white highlight under it like engraved Aqua text.
    title = QRectF(0, 34, WIDTH, 30)
    painter.setFont(font(20))
    painter.setPen(QColor(255, 255, 255, 200))
    painter.drawText(title.translated(0, 1), Qt.AlignmentFlag.AlignCenter, "Drag Synclassic into Applications")
    painter.setPen(QColor("#3b4350"))
    painter.drawText(title, Qt.AlignmentFlag.AlignCenter, "Drag Synclassic into Applications")

    # A glossy Aqua-blue arrow between the icons.
    left = APP_AT[0] + ICON_SIZE / 2 + 22
    right = APPLICATIONS_AT[0] - ICON_SIZE / 2 - 22
    y = APP_AT[1]
    shaft, head = 9.0, 22.0
    arrow = QPainterPath()
    arrow.moveTo(left, y - shaft)
    arrow.lineTo(right - head, y - shaft)
    arrow.lineTo(right - head, y - head)
    arrow.lineTo(right, y)
    arrow.lineTo(right - head, y + head)
    arrow.lineTo(right - head, y + shaft)
    arrow.lineTo(left, y + shaft)
    arrow.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 28))
    painter.drawPath(arrow.translated(0, 2))  # shadow
    fill = QLinearGradient(0, y - head, 0, y + head)
    fill.setColorAt(0, QColor("#8ec5ff"))
    fill.setColorAt(0.5, QColor("#3d8ee8"))
    fill.setColorAt(1, QColor("#1f6fd1"))
    painter.setBrush(fill)
    painter.setPen(QPen(QColor("#1a5fb4"), 1))
    painter.drawPath(arrow)
    gloss = QPainterPath()
    gloss.addRoundedRect(QRectF(left + 3, y - shaft + 2, right - head - left - 6, shaft - 2), 3, 3)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 90))
    painter.drawPath(gloss)

    # The first time it's opened, and which version this is.
    painter.setFont(font(12))
    painter.setPen(QColor("#5b6472"))
    painter.drawText(QRectF(0, HEIGHT - 70, WIDTH, 18), Qt.AlignmentFlag.AlignCenter,
                     "Opening it the first time? System Settings → Privacy & Security → Open Anyway")
    painter.setFont(font(11))
    painter.setPen(QColor("#8a93a0"))
    painter.drawText(QRectF(0, HEIGHT - 46, WIDTH, 16), Qt.AlignmentFlag.AlignCenter,
                     f"Version {version}  ·  github.com/kerthmfy/synclassic")
    painter.end()
    return image


def make_dmg(app: pathlib.Path, dmg: pathlib.Path, icon: pathlib.Path | None = None) -> None:
    import dmgbuild

    from synclassic import __version__

    _qt, family = _app()
    with tempfile.TemporaryDirectory() as folder:
        background = pathlib.Path(folder) / "background.png"
        render_background(1, __version__, family).save(str(background))
        # dmgbuild finds background@2x.png next to it and makes one Retina image of both.
        render_background(2, __version__, family).save(str(background.with_name("background@2x.png")))
        settings = {
            "format": "UDZO",
            "files": [str(app)],
            "symlinks": {"Applications": "/Applications"},
            "icon": str(icon) if icon and icon.exists() else None,
            "background": str(background),
            "window_rect": ((200, 120), (WIDTH, HEIGHT + TITLE_BAR)),
            "default_view": "icon-view",
            "show_toolbar": False,
            "show_status_bar": False,
            "show_pathbar": False,
            "show_sidebar": False,
            "show_tab_view": False,
            "show_icon_preview": False,
            "icon_size": ICON_SIZE,
            "text_size": 13,
            "icon_locations": {app.name: APP_AT, "Applications": APPLICATIONS_AT},
        }
        dmg.unlink(missing_ok=True)
        dmgbuild.build_dmg(str(dmg), "Synclassic", settings=settings)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    make_dmg(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]),
             pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else None)
