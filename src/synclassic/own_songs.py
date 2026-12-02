"""Adding songs you already have (files on your Mac or an external drive) to a playlist.

The files stay where they are: nothing is copied, downloaded or changed inside them. Details you
change go into the library only (like Get Info). Before adding, each song is checked against the
library, so a song you have doesn't end up twice, or downloaded from YouTube as well:

- the same song is in the library but not downloaded yet: use your file for it (its download is
  never made);
- the same song is already downloaded: put that one in the playlist instead (or add yours anyway);
- this very file is already in the library: it's the same song, just put in the playlist.

If the drive isn't connected later, the songs stay in the library and on the iPod; they are only
copied again once the drive is back.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

from synclassic.convert import AUDIO
from synclassic.library import Library, LibraryPlaylist, LibraryTrack, track_key
from synclassic.models import Track
from synclassic.sources import folder
from synclassic.textnorm import core_title, normalize

SAME_LENGTH_MS = 2000  # two recordings this close in length are taken as the same song

# What to do with one song (the choices the Add Songs window offers).
ADD = "add"  # add your file as a song
USE = "use"  # use your file for the library's song that isn't downloaded yet
EXISTING = "existing"  # put the library's song in the playlist instead of your file
SKIP = "skip"  # leave it out

NOT_DOWNLOADED = ("pending", "unmatched", "failed")


@dataclass
class NewSong:
    track: Track
    already: LibraryTrack | None = None  # this very file is already in the library
    matches: list[LibraryTrack] = field(default_factory=list)  # library songs that look the same

    @property
    def waiting(self) -> LibraryTrack | None:
        """The same song in the library, still waiting to be downloaded (or not found on YouTube)."""
        return next((m for m in self.matches if m.status in NOT_DOWNLOADED), None)

    @property
    def match(self) -> LibraryTrack | None:
        return self.waiting or (self.matches[0] if self.matches else None)

    def choices(self) -> list[str]:
        """What can be done with it, the suggested choice first."""
        if self.already is not None or not self.matches:
            return [ADD, SKIP]
        if self.waiting is not None:
            return [USE, ADD, SKIP]
        return [EXISTING, ADD, SKIP]


def music_files(paths) -> list[pathlib.Path]:
    """The music files among `paths` (folders are looked through, subfolders too), each once."""
    found: dict[pathlib.Path, None] = {}
    for raw in paths:
        path = pathlib.Path(raw).expanduser()
        if path.is_dir():
            for inside in folder.audio_files(path):
                found.setdefault(inside.resolve())
        elif path.is_file() and path.suffix.lower() in AUDIO and not path.name.startswith("._"):
            found.setdefault(path.resolve())
    return list(found)


def read_songs(paths, should_stop=lambda: False) -> list[Track]:
    """Each music file's details (slow for many files: run it in the background)."""
    tracks = []
    for path in music_files(paths):
        if should_stop():
            break
        tracks.append(folder.read_song(path))
    return tracks


def _name(track: Track) -> tuple[str, str]:
    return normalize(track.primary_artist), core_title(track.title)


def same_length(a: Track, b: Track) -> bool:
    if a.duration_ms and b.duration_ms:
        return abs(a.duration_ms - b.duration_ms) <= SAME_LENGTH_MS
    return True  # a length is unknown: flag it rather than risk a second copy


def look_up(library: Library, tracks: list[Track]) -> list[NewSong]:
    """Each song, with what the library already has of it."""
    by_key: dict[str, LibraryTrack] = {}
    by_name: dict[tuple[str, str], list[LibraryTrack]] = {}
    for item in library.all_tracks():
        by_key[item.key] = item
        by_name.setdefault(_name(item.track), []).append(item)
    songs = []
    for track in tracks:
        key = track_key(track)
        matches = [t for t in by_name.get(_name(track), []) if t.key != key and same_length(track, t.track)]
        songs.append(NewSong(track, by_key.get(key), matches))
    return songs


def add(library: Library, songs: list[NewSong], choices: list[str], playlist: LibraryPlaylist,
        changes: list[dict] | None = None) -> dict[str, int]:
    """Put the songs in `playlist` as chosen. `changes`: per song, details you changed (title,
    artist, album, …), kept in the library only. Returns how many songs went each way."""
    changes = changes or [{} for _ in songs]
    counts = {ADD: 0, USE: 0, EXISTING: 0, SKIP: 0}
    ids = []
    for song, choice, changed in zip(songs, choices, changes):
        counts[choice] += 1
        if choice == ADD:
            track_id = library.upsert_track(song.track)
            if changed:
                library.edit_track(track_id, changed)
            ids.append(track_id)
        elif choice == USE:
            target = song.waiting
            if target is None:
                raise ValueError(f"{song.track.display()}: nothing in the library is waiting for this song")
            library.update_track(target.id, status="local", file_path=song.track.local_path, video_id=None,
                                 manual=True, match_score=None, match_notes="your own file", error=None)
            ids.append(target.id)
        elif choice == EXISTING:
            ids.append(song.match.id)  # type: ignore[union-attr]
    library.add_to_playlist(playlist, ids)
    return counts
