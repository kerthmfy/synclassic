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


def set_size_copy(ipod, sizes: dict[str, int]) -> None:
    """Give songs (by title) the second copy of their size, as iOpenPod and iTunes-style databases have."""
    db = read_db(ipod)
    for s in itunesdb.songs(db):
        if s.title in sizes:
            s.chunk.set_u32(itunesdb.MHIT_SIZE_COPY, sizes[s.title])
    ipod.database_path.write_bytes(itunesdb.serialize(db))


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
    synced = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    set_size_copy(ipod, {title: synced[title].size for title in ("New Song 1", "New Song 2")})
    db = read_db(ipod)  # gapless details another tool wrote for the old file (sample count, gapless flag)
    for s in itunesdb.songs(db):
        s.chunk.set_u64(0xBC, 123_456)
        s.chunk.header[0x100:0x102] = (1).to_bytes(2, "little")
    ipod.database_path.write_bytes(itunesdb.serialize(db))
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
    # The iPod stops a song after the second copy of its size, so it must be the new file's size too.
    assert fixed.chunk.u32(itunesdb.MHIT_SIZE_COPY) == on_ipod.stat().st_size != old.size
    assert fixed.chunk.u64(0xBC) == 0 and fixed.chunk.u16(0x100) == 0  # the old file's gapless details go
    assert abs(fixed.length_ms - MP4(on_ipod).info.length * 1000) < 2  # the new file's own length
    assert after["New Song 2"].chunk.u64(0xBC) == 123_456  # the song left alone keeps them
    tags = MP4(on_ipod).tags
    assert tags["\xa9nam"] == ["New Song 1"] and tags["covr"] and reencode.MARK in tags
    assert (ipod.root / after["New Song 2"].relative_path).read_bytes() == other  # left alone
    assert after["New Song 2"].chunk.u32(itunesdb.MHIT_SIZE_COPY) == before["New Song 2"].size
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


def test_songs_that_stop_early_get_their_size_corrected(tmp_path, ipod):
    """Synclassic 0.2.2 re-encoded songs but left their old size in the database's second size field:
    the iPod stopped them where the old file ended. Fix Squeaky Songs corrects that (nothing else)."""
    library = library_with(tmp_path, {"Mix": [song(1), song(2)]})
    first, second = library.playlist_tracks(library.playlist_by_name("Mix"))
    convert.mark_apple_aac(pathlib.Path(first.file_path))  # one Synclassic re-encoded, one it didn't
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    set_size_copy(ipod, {"New Song 1": 1000, "New Song 2": 1000})  # the old, smaller files' sizes
    before = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    files = {p: p.read_bytes() for p in (ipod.root / "iPod_Control" / "Music").rglob("*.m4a")}

    assert sorted(check(ipod).wrong_sizes) == ["Synclassic Artist - New Song 1", "Synclassic Artist - New Song 2"]
    stale = reencode.stale_sizes(ipod)
    assert [s.title for s in stale] == ["New Song 1"]  # not a song Synclassic didn't re-encode
    assert reencode.repair_sizes(ipod, stale, say=lambda s: None) == 1

    after = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    repaired = after["New Song 1"]
    assert repaired.chunk.u32(itunesdb.MHIT_SIZE_COPY) == (ipod.root / repaired.relative_path).stat().st_size
    assert repaired.size == before["New Song 1"].size and repaired.length_ms == before["New Song 1"].length_ms
    assert repaired.chunk.u32(itunesdb.MHIT_BITRATE) == before["New Song 1"].chunk.u32(itunesdb.MHIT_BITRATE)
    assert after["New Song 2"].chunk.u32(itunesdb.MHIT_SIZE_COPY) == 1000  # left alone
    assert {p: p.read_bytes() for p in files} == files  # no song file was touched
    assert reencode.stale_sizes(ipod) == [] and check(ipod).safe_to_manage
    assert check(ipod).wrong_sizes == ["Synclassic Artist - New Song 2"]  # still reported, for the user to see


def test_a_sync_corrects_songs_that_stop_early(tmp_path, ipod):
    library = library_with(tmp_path, {"Mix": [song(1)]})
    (first,) = library.playlist_tracks(library.playlist_by_name("Mix"))
    convert.mark_apple_aac(pathlib.Path(first.file_path))
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    set_size_copy(ipod, {"New Song 1": 1000})
    said = []
    sync.apply_plan(library, sync.make_plan(library, ipod), said.append)
    (synced,) = [s for s in itunesdb.songs(read_db(ipod)) if s.title == "New Song 1"]
    assert synced.chunk.u32(itunesdb.MHIT_SIZE_COPY) == (ipod.root / synced.relative_path).stat().st_size
    assert "Corrected 1 songs that stopped early on the iPod." in said and check(ipod).safe_to_manage


def damage(path: pathlib.Path) -> pathlib.Path:
    """Overwrite part of the audio with junk, like a broken download or copy."""
    data = bytearray(path.read_bytes())
    start = data.find(b"mdat") + 400
    data[start:start + 3000] = bytes((i * 7919) % 256 for i in range(3000))
    path.write_bytes(bytes(data))
    return path


def test_damaged_songs_get_a_fresh_copy_in_place(tmp_path, ipod):
    if not convert.apple_encoder():
        pytest.skip("needs ffmpeg with Apple's AAC encoder (aac_at)")
    library = library_with(tmp_path, {"Mix": [song(1), song(2)]})
    first, second = library.playlist_tracks(library.playlist_by_name("Mix"))
    for item in (first, second):
        youtube_aac(pathlib.Path(item.file_path))
        tags = MP4(item.file_path)
        tags["\xa9nam"] = [item.track.title]
        tags.save()
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    before = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    for title in ("New Song 1", "New Song 2"):
        damage(ipod.root / before[title].relative_path)
    assert not reencode.decodes_cleanly(ipod.root / before["New Song 1"].relative_path)
    fresh_file = make_audio(tmp_path / "fresh.m4a", seconds=4)  # a fresh download, a little longer
    asked = []

    def fresh(song, folder):
        asked.append((song.artist, song.title, song.album))
        return fresh_file if song.title == "New Song 1" else None  # no confident match for song 2

    result = reencode.fix(ipod, reencode.find(ipod), say=lambda s: None, fresh=fresh)
    assert result.replaced == ["Synclassic Artist - New Song 1"] and not result.fixed
    assert len(result.failed) == 1 and "no confident match" in result.failed[0]
    assert ("Synclassic Artist", "New Song 1", "New Album") in asked
    after = {s.title: s for s in itunesdb.songs(read_db(ipod))}
    fixed, old = after["New Song 1"], before["New Song 1"]
    assert (fixed.id, fixed.dbid, fixed.location) == (old.id, old.dbid, old.location)  # the same song
    on_ipod = ipod.root / fixed.relative_path
    assert reencode.decodes_cleanly(on_ipod) and abs(fixed.length_ms - 4000) < 150  # the new length
    tags = MP4(on_ipod).tags
    assert tags["\xa9nam"] == ["New Song 1"] and reencode.MARK in tags  # the iPod song's details stay
    assert after["New Song 2"].size == before["New Song 2"].size  # left as it was
    assert check(ipod).safe_to_manage


def test_damaged_song_without_a_fresh_copy_is_left_alone(tmp_path, ipod):
    if not convert.apple_encoder():
        pytest.skip("needs ffmpeg with Apple's AAC encoder (aac_at)")
    library = library_with(tmp_path, {"Mix": [song(1)]})
    (first,) = library.playlist_tracks(library.playlist_by_name("Mix"))
    youtube_aac(pathlib.Path(first.file_path))
    sync.apply_plan(library, sync.make_plan(library, ipod), lambda s: None)
    (song_on_ipod,) = [s for s in itunesdb.songs(read_db(ipod)) if s.title == "New Song 1"]
    path = damage(ipod.root / song_on_ipod.relative_path)
    damaged = path.read_bytes()
    result = reencode.fix(ipod, reencode.find(ipod), say=lambda s: None)
    assert not result.fixed and "damaged" in result.failed[0] and path.read_bytes() == damaged


def test_fresh_copy_takes_only_a_confident_match(tmp_path):
    from types import SimpleNamespace

    from synclassic import update
    from synclassic.matcher import Candidate, MatchResult

    downloads = []

    def download(video_id, destination, settings):
        downloads.append((video_id, settings.format))
        return SimpleNamespace(path=destination.with_suffix(".m4a"))

    class FakeMatcher:
        def __init__(self, status):
            self.status, self.seen = status, []

        def match(self, track):
            self.seen.append(track)
            return MatchResult(Candidate("abc123", track.title, track.artists, duration_s=200), 0.9, self.status)

    confident = FakeMatcher("matched")
    path = update.fresh_copy("PinkPantheress, Zara Larsson", "Stateside", "Fancy That", 185_000, tmp_path,
                             matcher=confident, download=download)
    assert path == tmp_path / "fresh.m4a" and downloads == [("abc123", "m4a")]
    assert confident.seen[0].artists == ["PinkPantheress", "Zara Larsson"] and confident.seen[0].duration_ms == 185_000
    assert update.fresh_copy("X", "Y", "", 1000, tmp_path, matcher=FakeMatcher("review"), download=download) is None
    assert len(downloads) == 1  # an unsure match is never downloaded
