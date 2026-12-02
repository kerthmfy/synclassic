"""Adding songs you already have (on your Mac or an external drive): never copied, never twice."""

from synclassic import config, own_songs
from synclassic.ipod import itunesdb, sync
from synclassic.library import Library
from synclassic.models import SourcePlaylist, Track
from synclassic.update import add_inputs, apply_source, needs_work
from tests.test_folder import flac
from tests.test_ipod_sync import ipod, library_with, playlist_titles, read_db, song  # noqa: F401  (fixture)


def test_your_songs_stay_on_your_drive_and_survive_it_being_unplugged(tmp_path, ipod):
    drive = tmp_path / "External" / "Music"
    first = flac(drive / "Band" / "a.flac", "Opening", "Band", "Album", 1)
    flac(drive / "Band" / "b.flac", "Later Song", "Band", "Album", 2)
    before = {p: p.read_bytes() for p in drive.rglob("*") if p.is_file()}
    library = Library(config.app_dir() / "library.db")

    tracks = own_songs.read_songs([first, drive])  # a file and its folder: each song once
    assert sorted(t.title for t in tracks) == ["Later Song", "Opening"]
    songs = own_songs.look_up(library, tracks)
    assert [s.choices()[0] for s in songs] == [own_songs.ADD, own_songs.ADD]
    playlist = library.new_playlist("My Songs")
    changes = [{"title": "Opening (Live)"} if t.title == "Opening" else {} for t in tracks]
    counts = own_songs.add(library, songs, [own_songs.ADD] * 2, playlist, changes)
    assert counts[own_songs.ADD] == 2
    items = library.playlist_tracks(playlist)
    assert sorted(i.track.title for i in items) == ["Later Song", "Opening (Live)"]
    assert all(i.status == "local" and i.file_path.startswith(str(drive.resolve())) for i in items)
    assert not any(needs_work(i, retry_failed=True) for i in items)  # never downloaded

    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    on_ipod = len(itunesdb.songs(read_db(ipod)))
    assert sorted(playlist_titles(read_db(ipod), "My Songs")) == ["Later Song", "Opening (Live)"]
    assert {p: p.read_bytes() for p in drive.rglob("*") if p.is_file()} == before  # your files: untouched

    (tmp_path / "External").rename(tmp_path / "Unplugged")  # the drive isn't connected
    plan = sync.make_plan(library, ipod)
    assert not plan.copy
    sync.apply_plan(library, plan, lambda s: None)
    assert len(itunesdb.songs(read_db(ipod))) == on_ipod
    assert sorted(playlist_titles(read_db(ipod), "My Songs")) == ["Later Song", "Opening (Live)"]
    assert len(library.playlist_tracks(playlist)) == 2


def test_a_song_you_have_is_never_downloaded_or_added_twice(tmp_path, ipod):
    waiting = Track("Not Downloaded", ["Synclassic Artist"], duration_ms=2000, spotify_id="w" * 22)
    library = library_with(tmp_path, {"Mix": [song(1), waiting]})
    mix = library.playlist_by_name("Mix")
    pending = {i.track.title: i for i in library.playlist_tracks(mix)}["Not Downloaded"]
    assert pending.status == "pending"
    drive = tmp_path / "Drive"
    tracks = own_songs.read_songs([
        flac(drive / "nd.flac", "Not Downloaded", "Synclassic Artist", "", 1, seconds=2),
        flac(drive / "one.flac", "New Song 1", "Synclassic Artist", "", 1, seconds=2.5),  # within 2 s
        flac(drive / "other.flac", "Something Else", "Synclassic Artist", "", 1, seconds=2),
    ])
    songs = own_songs.look_up(library, tracks)
    choice = {s.track.title: s.choices()[0] for s in songs}
    assert choice == {"Not Downloaded": own_songs.USE, "New Song 1": own_songs.EXISTING, "Something Else": own_songs.ADD}
    count = len(library.all_tracks())
    mine = library.new_playlist("Mine")
    own_songs.add(library, songs, [s.choices()[0] for s in songs], mine)
    assert len(library.all_tracks()) == count + 1  # only "Something Else" is new
    assert [i.track.title for i in library.playlist_tracks(mine)] == ["Not Downloaded", "New Song 1", "Something Else"]

    used = library.track(pending.id)
    assert used.status == "local" and used.file_path == str((drive / "nd.flac").resolve())
    assert not needs_work(used, retry_failed=True)  # its download is never made
    apply_source(library, mix, SourcePlaylist("Mix", [song(1), waiting]))  # updated from Spotify
    assert library.track(pending.id).status == "local"
    plan = sync.make_plan(library, ipod)
    assert pending.key in {i.key for i in plan.copy}  # your file goes on the iPod for it


def test_the_same_file_is_one_song(tmp_path):
    folder = tmp_path / "My Music"
    path = flac(folder / "a.flac", "Opening", "Band", "Album", 1)
    library = Library(config.app_dir() / "library.db")
    add_inputs(library, [str(folder)], None, None, lambda s: None)  # already a music-folder playlist
    (in_folder,) = library.all_tracks()
    songs = own_songs.look_up(library, own_songs.read_songs([path, path]))
    assert len(songs) == 1 and songs[0].already.id == in_folder.id and not songs[0].matches
    mine = library.new_playlist("Mine")
    own_songs.add(library, songs, [own_songs.ADD], mine)
    assert [i.id for i in library.playlist_tracks(mine)] == [in_folder.id]
    assert len(library.all_tracks()) == 1


def test_dropping_songs_on_the_window_adds_them_to_a_new_playlist(tmp_path, monkeypatch):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui import add_songs_dialog, main_window
    from synclassic.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    waiting = Track("Not Downloaded", ["Synclassic Artist"], duration_ms=2000, spotify_id="w" * 22)
    library_with(tmp_path, {"Mix": [song(1), waiting]}).close()
    drive = tmp_path / "Drive"
    flac(drive / "nd.flac", "Not Downloaded", "Synclassic Artist", "", 1, seconds=2)
    flac(drive / "x.flac", "Something Else", "Synclassic Artist", "", 1, seconds=2)
    flac(drive / "y.flac", "Leave Me", "Synclassic Artist", "", 1, seconds=2)
    window = MainWindow()

    seen = {}

    def answer(dialog):
        seen["notes"] = {dialog.rows[n].text(0): dialog.rows[n].text(4) for n in range(len(dialog.rows))}
        for n, row in enumerate(dialog.rows):
            if row.text(0) == "Something Else":
                row.setText(2, "My Album")  # changed in the window
            if row.text(0) == "Leave Me":
                dialog.boxes[n].setCurrentIndex(dialog.boxes[n].findData("skip"))
        dialog.playlist.setCurrentIndex(dialog.playlist.findData(add_songs_dialog.NEW_PLAYLIST))
        dialog.name.setText("From the Drive")
        seen["button"] = dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).text()
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(add_songs_dialog.AddSongsDialog, "exec", answer)
    monkeypatch.setattr(main_window, "run_in_background",  # straight away instead of in a thread
                        lambda owner, work, done, failed: done(work(type("T", (), {"should_stop": lambda: False}))))
    window.table.files_dropped.emit([str(drive)])  # what dropping the folder from Finder sends

    assert seen["notes"]["Not Downloaded"] == "Waiting to download" and seen["notes"]["Something Else"] == ""
    assert seen["button"] == "Add 2 Songs"
    playlist = window.library.playlist_by_name("From the Drive")
    items = {i.track.title: i for i in window.library.playlist_tracks(playlist)}
    assert set(items) == {"Not Downloaded", "Something Else"}
    assert items["Not Downloaded"].status == "local" and items["Something Else"].track.album == "My Album"
    assert window.current_key == playlist.id
    app.processEvents()
    window.close()


def test_hi_res_wav_is_converted_and_more_formats_are_taken(tmp_path):
    import subprocess

    from synclassic import convert

    def wav(name, rate, codec):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-ar", str(rate),
                        "-c:a", codec, str(path)], check=True)
        return path

    assert convert.target_for(wav("cd.wav", 44100, "pcm_s16le"), 1000) is None  # plays as it is
    assert convert.target_for(wav("hires.wav", 96000, "pcm_s24le"), 1000) == convert.Target("alac")
    assert convert.target_for(wav("deep.wav", 44100, "pcm_s24le"), 1000) == convert.Target("alac")
    assert convert.target_for(wav("deep.wav", 44100, "pcm_s24le"), 1000, apple=False) is None  # Rockbox plays it
    for name in ("a.dsf", "b.aifc", "c.tak", "d.mp2"):
        (tmp_path / name).write_bytes(b"x")
    assert {p.name for p in own_songs.music_files([tmp_path])} >= {"a.dsf", "b.aifc", "c.tak", "d.mp2"}


def test_music_files_chosen_in_add_playlists_go_to_add_songs(tmp_path, monkeypatch):
    import pytest

    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from synclassic.gui import add_dialog
    from synclassic.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    song_file = flac(tmp_path / "Drive" / "a.flac", "Opening", "Band", "Album", 1)
    window = MainWindow()
    handed = []
    monkeypatch.setattr(window, "add_own_songs", lambda paths: handed.append(paths))

    def pick(dialog):
        dialog.tabs.setCurrentIndex(2)
        monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(song_file)], ""))
        dialog._choose_file()
        assert dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).isEnabled()
        dialog._accept()
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(add_dialog.AddDialog, "exec", pick)
    window.add_playlists()
    assert handed == [[str(song_file)]]
    assert window.library.playlists() == []  # no playlist made of the files themselves
    app.processEvents()
    window.close()


def test_your_own_file_is_never_deleted(tmp_path):
    from synclassic import organize, update
    from tests.conftest import make_audio

    waiting = Track("Not Downloaded", ["Synclassic Artist"], duration_ms=2000, spotify_id="w" * 22)
    library = library_with(tmp_path, {"Mix": [waiting]})
    yours = flac(tmp_path / "Drive" / "nd.flac", "Not Downloaded", "Synclassic Artist", "", 1, seconds=2)
    songs = own_songs.look_up(library, own_songs.read_songs([yours]))
    own_songs.add(library, songs, [own_songs.USE], library.new_playlist("Mine"))
    item = library.track(songs[0].waiting.id)
    before = yours.read_bytes()

    # "Use My Own File…" with another file: the song's old file is yours, so it stays.
    other = make_audio(tmp_path / "other.m4a")
    saved = update.use_own_file(library, item, other, config.load_settings())
    assert yours.read_bytes() == before and config.load_settings().owns(saved)
    # Cleaning up a song whose file is yours: the file stays.
    import dataclasses

    organize.remove_song_file(library, dataclasses.replace(item, file_path=str(yours)))
    assert yours.read_bytes() == before
    # Synclassic's own copy does go.
    organize.remove_song_file(library, library.track(item.id))
    assert not saved.exists()
