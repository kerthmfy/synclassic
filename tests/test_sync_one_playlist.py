"""Syncing just one playlist ("Update & Sync This Playlist", `synclassic ipod sync --only NAME`):
that playlist is updated on the iPod and nothing else changes."""

import pathlib

import pytest

from synclassic import cli
from synclassic.ipod import itunesdb, prefs, sync
from synclassic.models import SourcePlaylist
from synclassic.update import apply_source
from tests.conftest import make_audio
from tests.test_ipod_sync import ipod, library_with, playlist_titles, read_db, song  # noqa: F401  (fixture)


def set_songs(library, tmp_path, name, tracks):
    """The playlist changed at its source (as after an Update), with the new songs downloaded."""
    playlist = library.playlist_by_name(name)
    apply_source(library, playlist, SourcePlaylist(name, tracks))
    for item in library.playlist_tracks(playlist):
        if not item.has_file:
            from synclassic import config

            path = config.load_settings().music_path / "files" / f"{item.id}.m4a"
            make_audio(path, seconds=2)
            library.update_track(item.id, status="downloaded", file_path=str(path))


def titles_on_ipod(ipod):
    return {s.title for s in itunesdb.songs(read_db(ipod))}


def test_only_that_playlist_changes(tmp_path, ipod):
    library = library_with(tmp_path, {"Gym": [song(1), song(2)], "Chill": [song(3)]})
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    set_songs(library, tmp_path, "Gym", [song(1), song(4)])  # 2 taken out, 4 added
    set_songs(library, tmp_path, "Chill", [song(3), song(5)])  # also changed, but not synced now

    gym = library.playlist_by_name("Gym")
    plan = sync.make_plan(library, ipod, only=sync.playlist_key(gym))
    assert [i.track.title for i in plan.copy] == ["New Song 4"]  # not Chill's new song
    assert [p.library.name for p in plan.playlists] == ["Gym"]
    assert [s.title for s in plan.remove_songs] == ["New Song 2"]
    assert plan.remove_playlists == [] and plan.only == "Gym"
    assert any("only “Gym”" in line for line in plan.summary())
    sync.apply_plan(library, plan, lambda s: None)

    db = read_db(ipod)
    assert playlist_titles(db, "Gym") == ["New Song 1", "New Song 4"]
    assert playlist_titles(db, "Chill") == ["New Song 3"]  # left as it was
    assert playlist_titles(db, "Old Mix") is not None  # the iPod's own playlist too
    assert "New Song 5" not in titles_on_ipod(ipod) and "New Song 2" not in titles_on_ipod(ipod)

    # A full sync afterwards brings Chill up to date as usual.
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    assert playlist_titles(read_db(ipod), "Chill") == ["New Song 3", "New Song 5"]


def test_a_song_another_playlist_has_stays(tmp_path, ipod):
    library = library_with(tmp_path, {"Gym": [song(1), song(2), song(3)], "Chill": [song(2)]})
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    set_songs(library, tmp_path, "Chill", [song(2), song(3)])  # Chill wants 3 now, not synced yet
    set_songs(library, tmp_path, "Gym", [song(1)])  # 2 and 3 taken out of Gym
    plan = sync.make_plan(library, ipod, only=sync.playlist_key(library.playlist_by_name("Gym")))
    assert plan.remove_songs == []  # 2 is in Chill on the iPod; 3 is wanted by Chill in the library
    sync.apply_plan(library, plan, lambda s: None)
    assert playlist_titles(read_db(ipod), "Gym") == ["New Song 1"]
    assert {"New Song 2", "New Song 3"} <= titles_on_ipod(ipod)


def test_a_playlist_not_chosen_for_this_ipod_isnt_synced(tmp_path, ipod):
    library = library_with(tmp_path, {"Gym": [song(1)], "Chill": [song(2)]})
    prefs.update(ipod, playlists=[sync.playlist_key(library.playlist_by_name("Chill"))])
    with pytest.raises(sync.SyncError, match="isn't chosen for this iPod"):
        sync.make_plan(library, ipod, only=sync.playlist_key(library.playlist_by_name("Gym")))


def test_cli_only(tmp_path, ipod, capsys, monkeypatch):
    library = library_with(tmp_path, {"Gym": [song(1)], "Chill": [song(2)]})
    monkeypatch.setattr(cli, "open_library", lambda: library)
    monkeypatch.setenv("SYNCLASSIC_IPOD", str(ipod.root))
    assert cli.main(["ipod", "sync", "--only", "Gym", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "only “Gym”" in out and "Create “Gym”" in out and "Chill" not in out
    assert cli.main(["ipod", "sync", "--only", "Nope", "--dry-run"]) == 1
    assert "There's no playlist “Nope”" in capsys.readouterr().out
    assert pathlib.Path(ipod.database_path).is_file()


def test_update_and_sync_this_playlist_in_the_app(tmp_path, ipod, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui.main_window import MainWindow
    from tests.test_gui import wait_until

    library = library_with(tmp_path, {"Gym": [song(1)], "Chill": [song(2)]})
    gym = library.playlist_by_name("Gym")
    library.close()
    monkeypatch.setenv("SYNCLASSIC_IPOD", str(ipod.root))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindow()
    assert wait_until(app, lambda: window.ipod is not None)
    updated, synced = [], []
    monkeypatch.setattr(window, "start_update", lambda ids, after=None, **k: (updated.append(ids), after and after()))
    monkeypatch.setattr(window, "sync_ipod", lambda quick=False, only=None: synced.append((quick, only)))
    window.current_key = gym.id
    window._show_current()
    assert window.update_sync_one.isVisibleTo(window)
    window.update_sync_one.click()
    assert updated == [[gym.id]] and synced == [(True, sync.playlist_key(gym))]
    window.close()


def test_the_update_and_sync_button_asks_what_to_do(tmp_path, monkeypatch):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    library_with(tmp_path, {"R&B": [song(1)]}).close()
    window = MainWindow()
    started = []
    monkeypatch.setattr(window, "start_update", lambda *a, **k: started.append(a))
    shown = []
    real_menu = window.update_sync_menu
    monkeypatch.setattr(window, "update_sync_menu", lambda: type("Menu", (), {"exec": lambda self, at: shown.append(at)})())
    window.update_sync_button.click()  # a click only shows the menu: nothing starts
    assert shown and not started
    monkeypatch.setattr(window, "update_sync_menu", real_menu)
    texts = lambda menu: [a.text() for a in menu.actions() if a.text()]  # noqa: E731
    enabled = lambda menu: {a.text(): a.isEnabled() for a in menu.actions() if a.text()}  # noqa: E731
    menu = window.update_sync_menu()
    assert texts(menu) == ["Sync iPod Now", "Update && Sync Everything", "Plug in your iPod to sync"]
    assert not enabled(menu)["Sync iPod Now"]

    window.ipod = object()  # plugged in, a playlist open
    window.current_key = window.library.playlist_by_name("R&B").id
    menu = window.update_sync_menu()
    assert texts(menu) == ["Sync iPod Now", "Update && Sync “R&&B”", "Update && Sync Everything"]
    assert all(enabled(menu).values())
    window.ipod = None
    [a for a in menu.actions() if a.text() == "Update && Sync Everything"][0].trigger()
    assert started == [(None,)]  # every playlist
    app.processEvents()
    window.close()
