"""Star ratings, like iTunes: set in Synclassic or on the iPod, and kept the same in both."""

from synclassic.ipod import itunesdb, sync
from tests.test_ipod_sync import ipod, library_with, read_db, song  # noqa: F401  (fixture)


def ratings_on_ipod(ipod):
    return {s.title: s.rating // 20 for s in itunesdb.songs(read_db(ipod)) if s.title.startswith("New Song")}


def test_ratings_go_both_ways(tmp_path, ipod):
    library = library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]})
    ids = {i.track.title: i.id for i in library.playlist_tracks(library.playlist_by_name("Mix"))}
    library.set_rating([ids["New Song 1"]], 5)  # rated in Synclassic before the first sync
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert ratings_on_ipod(ipod) == {"New Song 1": 5, "New Song 2": 0, "New Song 3": 0}
    assert library.ratings_for_ipod() == {} and library.ratings() == {ids["New Song 1"]: 5}

    # Rated on the iPod (as merged from its Play Counts file): it comes back to the library.
    db = read_db(ipod)
    (two,) = [s for s in itunesdb.songs(db) if s.title == "New Song 2"]
    two.chunk.set_u8(itunesdb.MHIT_RATING, 60)
    ipod.database_path.write_bytes(itunesdb.serialize(db))
    library.set_rating([ids["New Song 3"]], 4)  # and one changed here meanwhile
    library.set_rating([ids["New Song 1"]], 0)  # taken off here
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert ratings_on_ipod(ipod) == {"New Song 1": 0, "New Song 2": 3, "New Song 3": 4}
    assert library.ratings() == {ids["New Song 2"]: 3, ids["New Song 3"]: 4}
    assert library.ratings_for_ipod() == {}


def test_click_the_stars(tmp_path, monkeypatch):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QRect

    from synclassic.gui.main_window import MainWindow
    from synclassic.gui.widgets import STARS_ROLE, StarRatingDelegate

    delegate = StarRatingDelegate()
    rect = QRect(100, 0, 80, 20)
    assert [delegate.stars_at(x, rect) for x in (100, 107, 119, 133, 160, 175)] == [0, 1, 1, 3, 5, 5]

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]}).close()
    window = MainWindow()
    playlist = window.library.playlist_by_name("Mix")
    window.current_key = playlist.id
    window.refresh()
    rows = [window.table.topLevelItem(i) for i in range(window.table.topLevelItemCount())]
    ids = [r.data(0, 0x0100) for r in rows]
    window.rate_songs(ids[0], 4)  # one song, not selected
    assert window.library.ratings() == {ids[0]: 4} and rows[0].data(7, STARS_ROLE) == 4
    rows[1].setSelected(True)
    rows[2].setSelected(True)
    window.rate_songs(ids[2], 2)  # a selected song: all the selected ones
    assert window.library.ratings() == {ids[0]: 4, ids[1]: 2, ids[2]: 2}
    assert window.library.ratings_for_ipod() == {ids[0]: 4, ids[1]: 2, ids[2]: 2}  # for the next sync
    window.refresh()
    assert [window.table.topLevelItem(i).data(7, STARS_ROLE) for i in range(3)] == [4, 2, 2]

    # Pointing at a rating previews it (the click then gives exactly that); leaving clears it.
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    window.show()
    app.processEvents()
    cell = window.table.visualRect(window.table.model().index(0, 7))
    spot = QPointF(cell.left() + 6 + 13 * 2.5, cell.center().y())  # on the third star
    move = QMouseEvent(QEvent.Type.MouseMove, spot, spot, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)
    window.stars.eventFilter(window.table.viewport(), move)
    assert window.stars.hover is not None and window.stars.stars_at(window.stars.hover[1], cell) == 3
    window.stars.eventFilter(window.table.viewport(), QEvent(QEvent.Type.Leave))
    assert window.stars.hover is None
    # Just pointing, no click: the rows' area reports the pointer, and hover events work too.
    from PySide6.QtGui import QHoverEvent

    assert window.table.viewport().hasMouseTracking()
    hover = QHoverEvent(QEvent.Type.HoverMove, spot, spot, QPointF(-1, -1))
    QtWidgets.QApplication.sendEvent(window.table.viewport(), hover)
    assert window.stars.hover is not None and window.stars.stars_at(window.stars.hover[1], cell) == 3
    # Pointing anywhere on a song's row gets its rating ready (no click needed).
    name = window.table.visualRect(window.table.model().index(1, 1)).center()
    QtWidgets.QApplication.sendEvent(window.table.viewport(), QHoverEvent(QEvent.Type.HoverMove, QPointF(name), QPointF(name), QPointF(-1, -1)))
    assert window.stars.hover is None and window.stars.hover_row.row() == 1 and window.stars.hover_row.column() == 7
    app.processEvents()
    window.close()


def test_rate_songs_on_the_ipod_page(tmp_path, ipod):
    from synclassic.ipod import manage

    first = itunesdb.songs(read_db(ipod))[0]
    manage.edit_songs(ipod, [first.id], {"rating": 5}, make_backup=False)
    assert itunesdb.songs(read_db(ipod))[0].rating == 100
    manage.edit_songs(ipod, [first.id], {"rating": 0}, make_backup=False)
    assert itunesdb.songs(read_db(ipod))[0].rating == 0


def test_the_rating_column_fits_five_stars(tmp_path):
    import pytest

    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from synclassic.gui.ipod_views import COLUMNS, SongTable
    from synclassic.gui.widgets import StarRatingDelegate

    app = QApplication.instance() or QApplication([])
    needed = StarRatingDelegate.LEFT + 5 * StarRatingDelegate.STAR
    table = SongTable()
    table.resize(500, 300)  # a narrow window: the rating column keeps its width
    app.processEvents()
    assert table.horizontalHeader().sectionSize(COLUMNS.index("Rating")) >= needed
    table.deleteLater()


def test_a_rating_changed_during_a_sync_isnt_lost(tmp_path, ipod):
    from synclassic.ipod import sync as sync_module

    library = library_with(tmp_path, {"Mix": [song(1), song(2)]})
    ids = {i.track.title: i.id for i in library.playlist_tracks(library.playlist_by_name("Mix"))}
    library.set_rating([ids["New Song 1"]], 4)
    real = sync_module._exchange_ratings

    def meanwhile(*args):
        updates = real(*args)
        library.set_rating([ids["New Song 1"]], 2)  # you click 2 stars while the sync runs
        return updates

    sync_module._exchange_ratings = meanwhile
    try:
        sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    finally:
        sync_module._exchange_ratings = real
    assert ratings_on_ipod(ipod)["New Song 1"] == 4  # what the sync had
    assert library.ratings_for_ipod() == {ids["New Song 1"]: 2}  # yours stays, for the next sync
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert ratings_on_ipod(ipod)["New Song 1"] == 2 and library.ratings_for_ipod() == {}
