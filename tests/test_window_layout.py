"""The window's layout: it fits at its smallest size, remembers how you left it, and its pieces
(button rows, album grid, LCD, welcome page) behave when the window is resized."""

import os
import time

import pytest

from tests.test_gui import wait_until
from tests.test_ipod_sync import ipod  # noqa: F401  (fixture: a fake iPod)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_everything_fits_in_the_smallest_window(app, ipod, monkeypatch):  # noqa: F811
    """At its minimum size nothing overlaps or is cut off (the Search box used to sit on the LCD
    and the iPod page's buttons were cut off: the contents needed 1031 px of a 900 px window)."""
    from synclassic.gui.main_window import MainWindow

    monkeypatch.setenv("SYNCLASSIC_IPOD", str(ipod.root))
    window = MainWindow()
    window.show()
    assert wait_until(app, lambda: window.ipod_contents is not None)
    needed, smallest = window.minimumSizeHint(), window.minimumSize()
    assert needed.width() <= smallest.width() and needed.height() <= smallest.height(), (needed, smallest)

    # The iPod page: everything shows at the usual size, and a small window scrolls it (not cuts it off).
    window.stack.setCurrentIndex(2)
    page = window.stack.widget(2)
    window.resize(1180, 740)
    app.processEvents()
    assert page.verticalScrollBar().maximum() == 0
    window.resize(900, 560)
    app.processEvents()
    assert page.verticalScrollBar().maximum() > 0
    assert page.widget().height() >= page.widget().heightForWidth(page.widget().width())
    window.close()


def test_window_size_sidebar_and_columns_are_remembered(app):
    from synclassic.gui.main_window import MainWindow

    window = MainWindow()
    window.show()
    window.resize(900, 640)  # the offscreen test screen is only 800 wide, so the height tells
    window.body_split.setSizes([300, 700])
    window.table.header().resizeSection(2, 260)
    window.ipod_songs.horizontalHeader().resizeSection(3, 240)
    app.processEvents()
    window.close()

    again = MainWindow()
    again.show()
    app.processEvents()
    assert again.height() == 640
    assert again.body_split.sizes()[0] == 300
    assert again.table.header().sectionSize(2) == 260
    assert all(table.horizontalHeader().sectionSize(3) == 240 for table in again._ipod_tables())
    again.close()


def test_ipod_song_lists_share_column_widths(app):
    from synclassic.gui.main_window import MainWindow

    window = MainWindow()
    window.albums_page.songs.horizontalHeader().resizeSection(2, 222)
    assert all(table.horizontalHeader().sectionSize(2) == 222 for table in window._ipod_tables())
    window.close()


def test_activity_log_can_be_dragged_taller(app):
    from synclassic.gui.main_window import MainWindow

    window = MainWindow()
    window.show()
    window.log_action.trigger()
    app.processEvents()
    total = sum(window.log_split.sizes())
    window.log_split.setSizes([total - 200, 200])
    app.processEvents()
    assert window.log.height() == 200  # it used to be fixed at 130
    window.close()

    again = MainWindow()
    again.show()
    again.log_action.trigger()
    app.processEvents()
    assert again.log.height() == 200
    again.close()


def test_a_new_library_opens_on_the_welcome_page(app):
    from synclassic.gui.main_window import MainWindow

    window = MainWindow()
    assert window.stack.currentIndex() == 1  # not Find Music: nothing to show yet
    window.close()


def test_button_rows_wrap_instead_of_being_cut_off(app):
    from synclassic.gui.widgets import FlowRow

    row = FlowRow()
    buttons = [QtWidgets.QPushButton(f"Button number {n}") for n in range(4)]
    for button in buttons:
        row.addWidget(button)
    one_line = row.sizeHint()
    assert row.heightForWidth(one_line.width()) == one_line.height()
    narrow = buttons[0].sizeHint().width() + 10
    assert row.heightForWidth(narrow) >= 4 * buttons[0].sizeHint().height()  # one button per line
    row.resize(narrow, row.heightForWidth(narrow))
    row.show()
    app.processEvents()
    assert all(button.geometry().right() < narrow for button in buttons)
    buttons[1].setMinimumWidth(buttons[1].sizeHint().width() + 40)  # like Update & Sync's 130 px
    app.processEvents()
    assert buttons[1].width() == buttons[1].minimumWidth()
    buttons[0].setText("A much longer label than before")  # like "Scrobble Now (12)"
    app.processEvents()
    assert buttons[0].width() == buttons[0].sizeHint().width()  # placed again at its new size
    row.close()


@pytest.mark.parametrize("width", [700, 900, 1100, 1468])
def test_album_grid_fills_each_row(app, width):
    """As many covers per row as fit, spread out: no cover-sized gap left on the right."""
    from synclassic.gui.ipod_views import COVER, AlbumGrid
    from synclassic.ipod.browse import Album

    grid = AlbumGrid()
    grid.set_albums([Album(f"Album {n}", "Artist") for n in range(20)])
    grid.resize(width, 600)
    grid.show()
    app.processEvents()
    columns = len({grid.visualRect(grid.model_.index(n, 0)).left() for n in range(20)})
    cell = grid.gridSize().width()
    assert cell >= COVER + 44  # every cover still has room around it
    assert columns * cell >= width - 30  # the cells cover the row (only the scroll bar's room is left)
    grid.close()


def test_lcd_text_scrolls_when_too_long(app):
    from synclassic.gui.widgets import LcdText

    label = LcdText("Short")
    label.resize(120, 20)
    label.show()
    app.processEvents()
    assert not label.overflows()
    label._pause.setInterval(10)
    label.setText("A song title much too long to fit in the little LCD display at once")
    assert label.overflows() and label.text().startswith("A song")
    deadline = time.monotonic() + 3
    while label.offset == 0 and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert label.offset > 0  # it moves after the pause
    label.setText("Short")
    assert label.offset == 0 and not label.overflows()
    label.close()


def test_long_sidebar_names_show_in_full_on_hover(app):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent

    from synclassic.gui.main_window import MainWindow

    window = MainWindow()
    window.show()
    window.body_split.setSizes([200, 800])
    long_name = "instrumentals for late nights and long drives home"
    window._add_source(long_name, 1, "playlist", None, "3 of 3 songs ready")
    window._add_source("yeah", 2, "playlist")
    app.processEvents()
    shown = []
    from synclassic.gui import widgets

    original = widgets.QToolTip.showText
    widgets.QToolTip.showText = lambda pos, text, *rest: shown.append(text)
    try:
        for row in (window.sidebar.topLevelItemCount() - 2, window.sidebar.topLevelItemCount() - 1):
            index = window.sidebar.model().index(row, 0)
            rect = window.sidebar.visualRect(index)
            event = QHelpEvent(QEvent.Type.ToolTip, rect.center(), window.sidebar.viewport().mapToGlobal(rect.center()))
            option = QtWidgets.QStyleOptionViewItem()
            option.rect, option.font = rect, window.sidebar.font()
            window.sidebar.itemDelegate().helpEvent(event, window.sidebar, option, index)
    finally:
        widgets.QToolTip.showText = original
    assert shown == [f"{long_name}\n3 of 3 songs ready"]  # the short name fits: no extra tooltip
    window.close()
