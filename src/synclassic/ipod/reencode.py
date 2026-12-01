"""Fix songs on the iPod that squeak: AAC that wasn't made by Apple's encoder.

Apple's iPod firmware plays YouTube's AAC with loud squeaks now and then (heard on a 5.5G; the
same song repackaged still squeaked, re-encoded with Apple's encoder it didn't). Other tools'
AAC (often YouTube's audio re-encoded with ffmpeg's own AAC encoder) is treated the same way, so
every song ends up made the same way. New songs are re-encoded on their way to the iPod
(convert.py); this fixes the ones already there, whichever tool put them on, in place:

1. the file is copied off the iPod and re-encoded with Apple's own AAC encoder at 256 kbps;
2. its sound must decode without errors; then every tag (details, cover, lyrics) is copied over,
   plus a mark that it's Apple-encoded, and it must be as long as the old one;
3. it replaces the old file under the same name, and the song's size (both copies of it, see
   itunesdb.MHIT_SIZE_COPY) and bitrate are updated in the iPod's database. It stays the same song:
   play counts, ratings, playlists and artwork stay.

Synclassic 0.2.2 left the second copy of the size alone, so the iPod stopped re-encoded songs where
the old, smaller file ended; `stale_sizes` finds those songs and `repair_sizes` corrects them.

Left alone: Apple Lossless and MP3, AAC that iTunes encoded (it has iTunes' own tags), and files
Synclassic already made with Apple's encoder (the mark), so a repair that stops can be run again.

A song whose own audio is damaged (it doesn't decode cleanly) can't be re-encoded from itself:
with `fresh` given, a fresh copy is downloaded (a confident match only) and goes into the same
iPod song instead, with the old file's tags; otherwise it's left as it is and reported.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from synclassic import convert
from synclassic.ipod import itunesdb
from synclassic.ipod.device import IPod

MARK = convert.APPLE_AAC_MARK
TARGET = convert.Target("aac", convert.YOUTUBE_AAC_KBPS)
BATCH = 40  # songs per database write (a repair that stops keeps everything before it)
WORKERS = 3

Say = Callable[[str], None]


def download_fresh(song: "Squeaky", folder: pathlib.Path) -> pathlib.Path | None:
    """The usual way to get a fresh copy: a confident YouTube Music match, downloaded."""
    from synclassic.update import fresh_copy

    return fresh_copy(song.artist, song.title, song.album, song.length_ms, folder)


@dataclass
class Squeaky:
    song_id: int
    title: str
    artist: str
    path: pathlib.Path  # the file on the iPod
    length_ms: int
    album: str = ""


class Damaged(convert.ConvertError):
    """The song's own audio doesn't decode cleanly."""


@dataclass
class FixResult:
    fixed: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)  # damaged songs that got a fresh copy
    failed: list[str] = field(default_factory=list)  # "Artist - Title (why)"
    added_bytes: int = 0


def _probe(path: pathlib.Path, run=subprocess.run) -> dict:
    result = run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name",
                  "-of", "json", str(path)],
                 capture_output=True, text=True, timeout=60)
    try:
        return (json.loads(result.stdout or "{}").get("streams") or [{}])[0]
    except ValueError:
        return {}


def needs_fix(path: pathlib.Path, run=subprocess.run) -> bool:
    """AAC that wasn't made by Apple's encoder (neither iTunes nor Synclassic's re-encode)?"""
    if path.suffix.lower() != ".m4a" or not path.is_file():
        return False
    if _probe(path, run).get("codec_name") != "aac":  # Apple Lossless (alac) plays fine
        return False
    try:
        from mutagen.mp4 import MP4

        tags = MP4(path).tags or {}
    except Exception:
        return True
    itunes = "----:com.apple.iTunes:iTunSMPB" in tags or str((tags.get("\xa9too") or [""])[0]).startswith("iTunes")
    return MARK not in tags and not itunes


def find(ipod: IPod, db: itunesdb.Chunk | None = None, run=subprocess.run,
         progress: Callable[[int, int], None] | None = None) -> list[Squeaky]:
    """The songs on the iPod whose AAC wasn't made by Apple's encoder (read only)."""
    db = db if db is not None else itunesdb.parse(ipod.database_path.read_bytes())
    songs = [s for s in itunesdb.songs(db) if s.location.lower().endswith(".m4a")]
    found = []
    for number, song in enumerate(songs, start=1):
        path = ipod.root / song.relative_path
        if needs_fix(path, run):
            found.append(Squeaky(song.id, song.title, song.artist, path, song.length_ms, song.album))
        if progress:
            progress(number, len(songs))
    return found


def stale_sizes(ipod: IPod, db: itunesdb.Chunk | None = None) -> list[Squeaky]:
    """Songs Synclassic re-encoded whose database entry still has the old file's size in its second
    size field (Synclassic 0.2.2 didn't update it). The iPod stops them early, where the old file ended."""
    db = db if db is not None else itunesdb.parse(ipod.database_path.read_bytes())
    found = []
    for song in itunesdb.songs(db):
        mhit, path = song.chunk, ipod.root / song.relative_path
        if len(mhit.header) < itunesdb.MHIT_SIZE_COPY + 4 or not mhit.u32(itunesdb.MHIT_SIZE_COPY):
            continue
        if not song.location.lower().endswith(".m4a") or not path.is_file():
            continue
        if mhit.u32(itunesdb.MHIT_SIZE_COPY) == path.stat().st_size:
            continue
        try:
            from mutagen.mp4 import MP4

            marked = MARK in (MP4(path).tags or {})
        except Exception:
            marked = False
        if marked:  # only songs Synclassic re-encoded: their file is the one that changed
            found.append(Squeaky(song.id, song.title, song.artist, path, song.length_ms, song.album))
    return found


def repair_sizes(ipod: IPod, songs: list[Squeaky], say: Say = print) -> int:
    """Put each song's real file size in its database entry (both size fields). Nothing else changes."""
    from synclassic.ipod.manage import EditSession

    session = EditSession(ipod, say)
    bitrates = {s.id: s.chunk.u32(itunesdb.MHIT_BITRATE) for s in itunesdb.songs(session.db)}
    for song in songs:
        session.editor.set_file_info(song.song_id, song.path.stat().st_size, bitrates.get(song.song_id, TARGET.kbps))
    session.commit()
    return len(songs)


def decodes_cleanly(path: pathlib.Path, run=subprocess.run) -> bool:
    """Does the sound decode from start to finish without errors? (Only the audio, not the cover.)"""
    check = run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],
                capture_output=True, text=True)
    # ffmpeg also reports a broken cover picture while opening the file; only the sound counts here.
    sound_errors = [line for line in check.stderr.splitlines() if "aac" in line.split("]")[0]]
    return check.returncode == 0 and not sound_errors


def reencode(source: pathlib.Path, out: pathlib.Path, run=subprocess.run,
             tags_from: pathlib.Path | None = None) -> None:
    """Apple-encoded 256 kbps AAC of `source` at `out`, with the tags of `tags_from` (default: the
    source itself); checked."""
    from mutagen.mp4 import MP4

    result = run(convert.command(source, out, TARGET, encoders={"aac_at"}), capture_output=True, text=True)
    if result.returncode != 0 or not out.is_file():
        raise convert.ConvertError((result.stderr or "ffmpeg failed").strip().splitlines()[-1])
    # Check the sound now, while the file is only audio (a damaged cover mustn't count against it).
    check = run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True)
    if check.returncode != 0 or check.stderr.strip():
        raise convert.ConvertError("the re-encoded file didn't decode cleanly")
    old, new = MP4(tags_from or source), MP4(out)
    if new.tags is None:
        new.add_tags()
    for key, value in (old.tags or {}).items():
        new.tags[key] = value
    new.save()
    convert.mark_apple_aac(out)
    old_seconds, new_seconds = MP4(source).info.length, MP4(out).info.length
    if abs(old_seconds - new_seconds) > 1.0:
        raise convert.ConvertError(f"the re-encoded file is {new_seconds:.1f} s long, not {old_seconds:.1f} s")


Fresh = Callable[[Squeaky, pathlib.Path], "pathlib.Path | None"]  # (song, folder) -> a fresh download


def fix(ipod: IPod, songs: list[Squeaky], say: Say = print, should_stop: Callable[[], bool] | None = None,
        progress: Callable[[int, int, str], None] | None = None, run=subprocess.run,
        fresh: Fresh | None = None) -> FixResult:
    """Re-encode `songs` in place on the iPod, in batches (each one a verified database write).
    `fresh` gets a fresh copy of a song whose own audio is damaged."""
    from synclassic.ipod.manage import EditSession, ManageError

    if not convert.apple_encoder():
        raise ManageError("Fixing squeaky songs needs ffmpeg with Apple's AAC encoder (aac_at); nothing was changed.")
    needed = sum(round(s.length_ms * TARGET.kbps / 8 * 1.03) + 200_000 - s.path.stat().st_size
                 for s in songs if s.path.is_file())
    free = ipod.disk_usage()[1]
    if needed > free - 500_000_000:
        raise ManageError(f"The fixed songs need about {needed / 1e9:.1f} GB more; the iPod has "
                          f"{free / 1e9:.1f} GB free. Nothing was changed.")
    result = FixResult()
    done = 0
    for start in range(0, len(songs), BATCH):
        if should_stop and should_stop():
            say("Stopped. The songs fixed so far stay fixed; run it again to do the rest.")
            break
        batch = songs[start:start + BATCH]
        session = EditSession(ipod, say, make_backup=start == 0)  # the database is backed up once
        with tempfile.TemporaryDirectory(prefix="synclassic-fix-") as tmp:
            def work(song: Squeaky) -> tuple[pathlib.Path, bool]:
                local = pathlib.Path(tmp) / f"{song.song_id}-in.m4a"
                out = pathlib.Path(tmp) / f"{song.song_id}.m4a"
                shutil.copyfile(song.path, local)
                if decodes_cleanly(local, run):
                    reencode(local, out, run)
                    return out, False
                if fresh is None:
                    raise Damaged("its audio is damaged; a fresh copy is needed")
                folder = pathlib.Path(tmp) / f"{song.song_id}-fresh"
                folder.mkdir()
                replacement = fresh(song, folder)
                if replacement is None:
                    raise Damaged("its audio is damaged, and no confident match was found to replace it "
                                  "(pick one by hand in Needs Attention, or delete it and sync it again)")
                if not decodes_cleanly(replacement, run):
                    raise Damaged("its audio is damaged, and so is the fresh copy")
                reencode(replacement, out, run, tags_from=local)  # the iPod song's own details stay
                return out, True

            with ThreadPoolExecutor(WORKERS) as pool:
                jobs = [(song, pool.submit(work, song)) for song in batch]
                for song, job in jobs:
                    done += 1
                    name = f"{song.artist} - {song.title}"
                    if progress:
                        progress(done, len(songs), name)
                    try:
                        out, was_replaced = job.result()
                        part = song.path.with_name(song.path.name + ".part")
                        shutil.copyfile(out, part)
                        if part.stat().st_size != out.stat().st_size:
                            part.unlink(missing_ok=True)
                            raise OSError("copying it to the iPod didn't verify")
                        old_size = song.path.stat().st_size
                        part.replace(song.path)  # same name: the iPod's database still points at it
                        size = song.path.stat().st_size
                        from mutagen.mp4 import MP4

                        length_ms = round(MP4(song.path).info.length * 1000)  # the new file's own length
                        session.editor.set_file_info(song.song_id, size, TARGET.kbps, length_ms)
                        (result.replaced if was_replaced else result.fixed).append(name)
                        result.added_bytes += size - old_size
                        verb = "Replaced (damaged) " if was_replaced else "Fixed "
                        say(f"[{done}/{len(songs)}] {verb}{name}")
                    except (OSError, convert.ConvertError, itunesdb.DatabaseError) as error:
                        result.failed.append(f"{name} ({error})")
                        say(f"[{done}/{len(songs)}] Couldn't fix {name}: {error}")
        session.commit()
    return result
