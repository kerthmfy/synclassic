"""Fixing squeaky songs on the iPod: AAC not made by Apple's encoder, re-encoded in place with it."""

import pathlib
import subprocess

import pytest
from mutagen.mp4 import MP4, MP4Cover

from synclassic import convert
from synclassic.ipod import itunesdb, reencode, sync
from synclassic.ipod.check import check
from tests.conftest import make_audio
from tests.test_ipod_sync import ipod, library_with, read_db, song  # noqa: F401  (fixture)

GOOGLE = "ISO Media file produced by Google Inc."


def youtube_aac(path: pathlib.Path) -> pathlib.Path:
    """An AAC file carrying YouTube's label on its audio track, as YouTube's downloads do."""
    plain = make_audio(path.with_name(path.stem + "-plain.m4a"), seconds=3)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(plain), "-c", "copy",
                    "-metadata:s:a:0", f"handler_name={GOOGLE}", str(path)], check=True)
    plain.unlink()
    return path


def itunes_encoded(path: pathlib.Path) -> pathlib.Path:
    tags = MP4(path)
    tags["----:com.apple.iTunes:iTunSMPB"] = [b" 00000000 00000840 000001C0 0000000000020000"]
    tags.save()
    return path


def test_which_songs_need_fixing(tmp_path):
    assert reencode.needs_fix(youtube_aac(tmp_path / "yt.m4a"))  # YouTube's AAC as downloaded
    assert reencode.needs_fix(make_audio(tmp_path / "ffmpeg.m4a"))  # another tool's ffmpeg AAC
    assert not reencode.needs_fix(itunes_encoded(make_audio(tmp_path / "itunes.m4a")))
    marked = make_audio(tmp_path / "marked.m4a")
    convert.mark_apple_aac(marked)
    assert not reencode.needs_fix(marked)  # already Apple-encoded by Synclassic
    lossless = tmp_path / "alac.m4a"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "alac",
                    str(lossless)], check=True)
    assert not reencode.needs_fix(lossless) and not reencode.needs_fix(tmp_path / "missing.m4a")


def test_squeaky_songs_are_reencoded_in_place(tmp_path, ipod):
    if not convert.apple_encoder():
        pytest.skip("needs ffmpeg with Apple's AAC encoder (aac_at)")
    library = library_with(tmp_path, {"Mix": [song(1), song(2)]})
    first, second = library.playlist_tracks(library.playlist_by_name("Mix"))
    path = youtube_aac(pathlib.Path(first.file_path))
    tags = MP4(path)
    tags["\xa9nam"], tags["covr"] = ["New Song 1"], [MP4Cover(b"\xff\xd8\xff\xe0" + b"0" * 200, MP4Cover.FORMAT_JPEG)]
    tags.save()
    itunes_encoded(pathlib.Path(second.file_path))
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    before = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    other = (ipod.root / before["New Song 2"].relative_path).read_bytes()

    found = reencode.find(ipod)
    assert [s.title for s in found] == ["New Song 1"]  # not the one iTunes encoded
    result = reencode.fix(ipod, found, say=lambda s: None)
    assert result.fixed == ["Synclassic Artist - New Song 1"] and not result.failed

    after = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    fixed, old = after["New Song 1"], before["New Song 1"]
    assert (fixed.id, fixed.dbid, fixed.location) == (old.id, old.dbid, old.location)  # the same song
    on_ipod = ipod.root / fixed.relative_path
    assert fixed.size == on_ipod.stat().st_size and fixed.chunk.u32(itunesdb.MHIT_BITRATE) == 256
    tags = MP4(on_ipod).tags
    assert tags["\xa9nam"] == ["New Song 1"] and tags["covr"] and reencode.MARK in tags
    assert (ipod.root / after["New Song 2"].relative_path).read_bytes() == other  # left alone
    assert reencode.find(ipod) == []  # running it again does nothing
    assert check(ipod).safe_to_manage


def test_fix_squeaky_songs_from_the_ipod_menu(tmp_path, ipod, monkeypatch):
    if not convert.apple_encoder():
        pytest.skip("needs ffmpeg with Apple's AAC encoder (aac_at)")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QMessageBox

    from synclassic.gui.main_window import MainWindow
    from tests.test_gui import wait_until

    library = library_with(tmp_path, {"Mix": [song(1)]})
    (first,) = library.playlist_tracks(library.playlist_by_name("Mix"))
    youtube_aac(pathlib.Path(first.file_path))
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    library.close()
    monkeypatch.setenv("SYNCLASSIC_IPOD", str(ipod.root))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindow()
    assert wait_until(app, lambda: window.ipod is not None)
    assert window.fix_squeaks_action in window.menuBar().actions()[1].menu().actions()  # iPod menu
    window.fix_squeaks_action.trigger()
    assert wait_until(app, lambda: window.job is None, seconds=60)
    assert reencode.find(ipod) == [] and "[1/1] Fixed Synclassic Artist - New Song 1" in window.log.toPlainText()
    window.close()
