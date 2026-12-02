"""Putting a playlist's songs in your own order: kept when the playlist is updated, and synced."""

from synclassic.ipod import sync
from synclassic.models import SourcePlaylist
from synclassic.update import apply_source
from tests.test_ipod_sync import ipod, library_with, playlist_titles, read_db, song  # noqa: F401  (fixture)


def titles(library, playlist):
    return [i.track.title for i in library.playlist_tracks(playlist)]


def test_your_order_stays_when_the_playlist_is_updated(tmp_path):
    library = library_with(tmp_path, {"Mix": [song(1), song(2), song(3), song(4)]})
    playlist = library.playlist_by_name("Mix")
    ids = {i.track.title: i.id for i in library.playlist_tracks(playlist)}
    assert not library.has_your_order(playlist)

    library.move_in_playlist(playlist, [ids["New Song 4"]], before=ids["New Song 1"])  # to the top
    library.move_in_playlist(playlist, [ids["New Song 2"]], before=None)  # to the end
    assert titles(library, playlist) == ["New Song 4", "New Song 1", "New Song 3", "New Song 2"]
    assert library.has_your_order(playlist)

    # Spotify's version changes: a song goes, a new one comes. Yours stays; the new one goes at the end.
    apply_source(library, playlist, SourcePlaylist("Mix", [song(1), song(2), song(4), song(5)]))
    assert titles(library, playlist) == ["New Song 4", "New Song 1", "New Song 2", "New Song 5"]

    # Several songs moved together keep their own order.
    library.move_in_playlist(playlist, [ids["New Song 2"], ids["New Song 1"]], before=ids["New Song 4"])
    assert titles(library, playlist) == ["New Song 1", "New Song 2", "New Song 4", "New Song 5"]

    library.forget_your_order(playlist)  # back to Spotify's order at the next update
    apply_source(library, playlist, SourcePlaylist("Mix", [song(1), song(2), song(4), song(5)]))
    assert titles(library, playlist) == ["New Song 1", "New Song 2", "New Song 4", "New Song 5"]
    assert not library.has_your_order(playlist)


def test_your_order_goes_on_the_ipod(tmp_path, ipod):
    library = library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]})
    playlist = library.playlist_by_name("Mix")
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 1", "New Song 2", "New Song 3"]
    ids = {i.track.title: i.id for i in library.playlist_tracks(playlist)}

    library.move_in_playlist(playlist, [ids["New Song 3"]], before=ids["New Song 1"])
    plan = sync.make_plan(library, ipod)
    assert not plan.copy  # only the order changes
    sync.apply_plan(library, plan, lambda s: None)
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 3", "New Song 1", "New Song 2"]


def test_a_removed_playlist_or_song_takes_its_order_with_it(tmp_path):
    library = library_with(tmp_path, {"Mix": [song(1), song(2)]})
    playlist = library.playlist_by_name("Mix")
    first, second = library.playlist_track_ids(playlist)
    library.move_in_playlist(playlist, [second], before=first)
    apply_source(library, playlist, SourcePlaylist("Mix", [song(1)]))  # song 2 left the playlist
    (orphan,) = [o for o in library.orphan_tracks() if o.id == second]
    library.delete_track(orphan.id)  # no leftover order row stops it
    library.remove_playlist(playlist)
    assert library.playlist_by_name("Mix") is None


def test_dragging_songs_in_the_window_reorders_the_playlist(tmp_path):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]}).close()
    window = MainWindow()
    playlist = window.library.playlist_by_name("Mix")
    window.current_key = playlist.id
    window.refresh()
    assert window.table.reorderable
    rows = lambda: [window.table.topLevelItem(i).text(1) for i in range(window.table.topLevelItemCount())]  # noqa: E731
    ids = {i.track.title: i.id for i in window.library.playlist_tracks(playlist)}

    window.table.reorder_requested.emit([ids["New Song 3"]], ids["New Song 1"])  # what a drag sends
    assert rows() == ["New Song 3", "New Song 1", "New Song 2"]
    assert [i.text(1) for i in window.table.selectedItems()] == ["New Song 3"]  # the moved song stays selected
    window.reorder_songs([ids["New Song 3"]], None)  # Move to Bottom
    assert rows() == ["New Song 1", "New Song 2", "New Song 3"] and window.library.has_your_order(playlist)
    app.processEvents()
    window.close()


def test_reordering_a_synced_playlist_on_the_ipod_keeps_the_order_in_the_library(tmp_path, ipod):
    from synclassic.ipod import itunesdb
    from synclassic.ipod.check import check

    library = library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]})
    playlist = library.playlist_by_name("Mix")
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    (view,) = [p for p in itunesdb.playlists(read_db(ipod), 2) if p.name == "Mix"]
    first, second, third = view.track_ids

    sync.reorder_synced_playlist(library, ipod, view.chunk.u64(0x1C), [third, first, second])
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 3", "New Song 1", "New Song 2"]
    assert titles(library, playlist) == ["New Song 3", "New Song 1", "New Song 2"]
    apply_source(library, playlist, SourcePlaylist("Mix", [song(1), song(2), song(3)]))  # updated from Spotify
    assert titles(library, playlist) == ["New Song 3", "New Song 1", "New Song 2"]
    plan = sync.make_plan(library, ipod)
    sync.apply_plan(library, plan, lambda s: None)  # the next sync keeps it
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 3", "New Song 1", "New Song 2"]
    assert check(ipod).safe_to_manage

    import pytest

    from synclassic.ipod.manage import ManageError

    with pytest.raises(ManageError):  # only the order may change
        sync.reorder_synced_playlist(library, ipod, view.chunk.u64(0x1C), [first, second])


def test_reordering_just_on_the_ipod_or_after_the_playlist_left_synclassic(tmp_path, ipod):
    from synclassic.ipod import itunesdb
    from synclassic.ipod.check import check

    library = library_with(tmp_path, {"Mix": [song(1), song(2), song(3)]})
    playlist = library.playlist_by_name("Mix")
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    (view,) = [p for p in itunesdb.playlists(read_db(ipod), 2) if p.name == "Mix"]
    pid = view.chunk.u64(0x1C)
    first, second, third = view.track_ids
    assert sync.library_playlist_for(library, ipod, pid).id == playlist.id

    # Just on the iPod: the library keeps its order, and the next sync puts it back.
    assert sync.reorder_synced_playlist(library, ipod, pid, [third, second, first], keep=False) is None
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 3", "New Song 2", "New Song 1"]
    assert titles(library, playlist) == ["New Song 1", "New Song 2", "New Song 3"]
    assert not library.has_your_order(playlist)
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 1", "New Song 2", "New Song 3"]

    # Removed from Synclassic but still on the iPod: it can still be reordered there.
    library.remove_playlist(playlist)
    assert sync.library_playlist_for(library, ipod, pid) is None
    assert sync.reorder_synced_playlist(library, ipod, pid, [second, third, first]) is None
    assert playlist_titles(read_db(ipod), "Mix") == ["New Song 2", "New Song 3", "New Song 1"]
    assert check(ipod).safe_to_manage


def test_a_failed_ipod_change_is_reported_once(tmp_path, ipod, monkeypatch):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui.main_window import MainWindow
    from synclassic.ipod.manage import ManageError
    from tests.test_gui import wait_until

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QMessageBox = QtWidgets.QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda parent, title, text, *a: shown.append(text)))
    monkeypatch.setattr(QMessageBox, "open", lambda self: shown.append(self.text()))
    window = MainWindow()
    window.ipod = ipod

    def refuse(ipod, backup):
        raise ManageError("The playlist changed on the iPod; nothing was reordered.")

    window._ipod_edit("Reordering…", refuse)
    assert wait_until(app, lambda: window.job is None)
    app.processEvents()
    assert shown == ["The playlist changed on the iPod; nothing was reordered.\n\nNothing on the iPod was changed."]
    window.ipod = None
    window.close()
