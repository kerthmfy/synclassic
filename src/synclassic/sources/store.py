"""Find Music: search songs and albums, then get them like any playlist song (found on YouTube
Music, downloaded, tagged).

Free catalogues, no account needed:
- Apple's (iTunes Search), searched first, in your own country's store (your Mac's region, unless
  Settings says otherwise). It gives accurate song info (track numbers, release dates, genres)
  and 1000 px covers.
- MusicBrainz's, for anything Apple's doesn't have, with covers from the Cover Art Archive.

Gotten albums become a collection each; single songs go to "Songs I Got". On the iPod they show
under Albums, Artists and Songs; they aren't made into iPod playlists.

The YouTube tab searches YouTube Music itself (songs first, then videos) and keeps the exact
recording you pick, which is how songs the catalogues lack get in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from synclassic.models import SourcePlaylist, Track
from synclassic.sources import musicbrainz
from synclassic.textnorm import core_title, normalize, split_artists

SEARCH_URL = "https://itunes.apple.com/search"
LOOKUP_URL = "https://itunes.apple.com/lookup"
ALBUM_KIND, SONGS_KIND = "store-album", "store-songs"
COLLECTION_KINDS = (ALBUM_KIND, SONGS_KIND)  # library "playlists" that aren't iPod playlists
SONGS_NAME = "Songs I Got"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Synclassic/1.0"


class StoreError(RuntimeError):
    pass


@dataclass
class StoreSong:
    id: str  # "it:456" (Apple), "mb:…" (MusicBrainz) or "yt:…" (a YouTube search result)
    title: str
    artist: str
    album: str
    album_artist: str
    album_id: str
    track_number: int
    disc_number: int
    duration_ms: int
    release_date: str
    genre: str
    artwork: str
    explicit: bool
    youtube_kind: str = ""  # selected YouTube search result: song or video


@dataclass
class StoreAlbum:
    id: str
    title: str
    artist: str
    year: str
    genre: str
    track_count: int
    artwork: str
    explicit: bool

    @property
    def name(self) -> str:
        return f"{self.title} — {self.artist}"


def default_country() -> str:
    """This Mac's region (e.g. PH), for Apple's catalogue."""
    try:
        from Foundation import NSLocale  # pyobjc, on macOS

        code = NSLocale.currentLocale().countryCode()
        if code:
            return str(code).upper()
    except Exception:
        pass
    import locale

    for value in (locale.getlocale()[0], locale.getdefaultlocale()[0] if hasattr(locale, "getdefaultlocale") else None):
        if value and "_" in value:
            return value.split("_")[1][:2].upper()
    return "US"


def country(setting: str | None) -> str:
    return (setting or "").strip().upper() or default_country()


def artwork(url: str | None, size: int = 1000) -> str:
    """A cover link at another size (Apple's, MusicBrainz's and Deezer's old links say their size)."""
    url = url or ""
    url = re.sub(r"/\d+x\d+bb(-\d+)?\.", f"/{size}x{size}bb.", url)  # Apple
    if "coverartarchive.org" in url:  # MusicBrainz: 250, 500 or 1200 px only
        wanted = 1200 if size >= 800 else 500 if size >= 400 else 250
        return re.sub(r"/front(-\d+)?$", f"/front-{wanted}", url)
    return re.sub(r"/\d+x\d+-000000-80-0-0\.jpg$", f"/{size}x{size}-000000-80-0-0.jpg", url)  # old Deezer covers


def _get(url: str, params: dict, session=None):
    http = session or requests
    try:
        response = http.get(url, params=params, timeout=20, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as error:
        from synclassic import errors

        raise StoreError(errors.friendly(error)) from error
    if response.status_code in (403, 429):
        raise StoreError("The music catalogue asks to slow down; try again in a minute.")
    if response.status_code != 200:
        raise StoreError(f"The music catalogue answered HTTP {response.status_code}.")
    try:
        body = response.json()
    except ValueError as error:
        raise StoreError("The music catalogue sent an unexpected answer.") from error
    if isinstance(body, dict) and body.get("error"):
        message = body["error"].get("message", "error") if isinstance(body["error"], dict) else str(body["error"])
        raise StoreError(f"The music catalogue said: {message}")
    return body


# --- Apple ----------------------------------------------------------------------------------------


def _apple_song(item: dict) -> StoreSong:
    return StoreSong(
        id=f"it:{item.get('trackId') or 0}", title=item.get("trackName", ""), artist=item.get("artistName", ""),
        album=item.get("collectionName", ""), album_artist=item.get("collectionArtistName") or item.get("artistName", ""),
        album_id=f"it:{item.get('collectionId') or 0}", track_number=int(item.get("trackNumber") or 0),
        disc_number=int(item.get("discNumber") or 0), duration_ms=int(item.get("trackTimeMillis") or 0),
        release_date=(item.get("releaseDate") or "")[:10], genre=item.get("primaryGenreName", ""),
        artwork=artwork(item.get("artworkUrl100")), explicit=item.get("trackExplicitness") == "explicit",
    )


def _apple_album(item: dict) -> StoreAlbum:
    return StoreAlbum(
        id=f"it:{item.get('collectionId') or 0}", title=item.get("collectionName", ""), artist=item.get("artistName", ""),
        year=(item.get("releaseDate") or "")[:4], genre=item.get("primaryGenreName", ""),
        track_count=int(item.get("trackCount") or 0), artwork=artwork(item.get("artworkUrl100")),
        explicit=item.get("collectionExplicitness") == "explicit",
    )


def apple_songs(term: str, where: str, session=None, limit: int = 50) -> list[StoreSong]:
    body = _get(SEARCH_URL, {"term": term, "media": "music", "entity": "song", "limit": limit, "country": where}, session)
    return [_apple_song(r) for r in body.get("results", []) if r.get("wrapperType") == "track" and r.get("kind") == "song"]


def apple_albums(term: str, where: str, session=None, limit: int = 50) -> list[StoreAlbum]:
    body = _get(SEARCH_URL, {"term": term, "media": "music", "entity": "album", "limit": limit, "country": where},
                session)
    return [_apple_album(r) for r in body.get("results", []) if r.get("wrapperType") == "collection"]


def apple_album(album_id: str, where: str, session=None) -> tuple[StoreAlbum, list[StoreSong]]:
    number = album_id.split(":")[-1]
    body = _get(LOOKUP_URL, {"id": number, "entity": "song", "country": where, "limit": 200}, session)
    results = body.get("results", [])
    albums = [_apple_album(r) for r in results if r.get("wrapperType") == "collection"]
    if not albums:
        raise StoreError("That album isn't in the catalogue any more.")
    songs = [_apple_song(r) for r in results if r.get("wrapperType") == "track" and r.get("kind") == "song"]
    songs.sort(key=lambda s: (s.disc_number, s.track_number))
    return albums[0], songs


# --- MusicBrainz (when Apple's catalogue has nothing) ---------------------------------------------


def _mb_song(item: dict) -> StoreSong:
    release = next((r for r in item.get("releases") or [] if r.get("title")), {})
    artist = musicbrainz.artists(item)
    return StoreSong(
        id=f"mb:{item.get('id') or ''}", title=item.get("title", ""), artist=artist,
        album=release.get("title", ""), album_artist=artist,
        album_id=f"mb:{release['id']}" if release.get("id") else "", track_number=0, disc_number=0,
        duration_ms=int(item.get("length") or 0), release_date=(release.get("date") or "")[:10], genre="",
        artwork=musicbrainz.cover_url(release["id"], 500) if release.get("id") else "", explicit=False,
    )


def _mb_album(item: dict) -> StoreAlbum:
    return StoreAlbum(
        id=f"mb:{item.get('id') or ''}", title=item.get("title", ""), artist=musicbrainz.artists(item),
        year=(item.get("date") or "")[:4], genre="", track_count=int(item.get("track-count") or 0),
        artwork=musicbrainz.cover_url(str(item.get("id") or ""), 500), explicit=False,
    )


def musicbrainz_songs(term: str, session=None, limit: int = 25) -> list[StoreSong]:
    try:
        recordings = musicbrainz.search_recordings(term, session, limit)
    except musicbrainz.MusicBrainzError as error:
        raise StoreError(str(error)) from error
    return [_mb_song(item) for item in recordings if item.get("id") and item.get("title")]


def musicbrainz_song(mbid: str, session=None) -> StoreSong | None:
    try:
        item = musicbrainz.recording(mbid, session)
    except musicbrainz.MusicBrainzError as error:
        raise StoreError(str(error)) from error
    return _mb_song(item) if item.get("id") and item.get("title") else None


def musicbrainz_albums(term: str, session=None, limit: int = 25) -> list[StoreAlbum]:
    try:
        releases = musicbrainz.search_releases(term, session, limit)
    except musicbrainz.MusicBrainzError as error:
        raise StoreError(str(error)) from error
    found = []
    for item in releases:
        kind = ((item.get("release-group") or {}).get("primary-type") or "").lower()
        if item.get("id") and item.get("title") and kind in ("", "album", "ep"):  # albums and EPs, not singles
            found.append(_mb_album(item))
    return found


def musicbrainz_album(mbid: str, session=None) -> tuple[StoreAlbum, list[StoreSong]]:
    try:
        body = musicbrainz.release(mbid, session)
    except musicbrainz.MusicBrainzError as error:
        raise StoreError(str(error)) from error
    artist = musicbrainz.artists(body)
    album = StoreAlbum(id=f"mb:{mbid}", title=body.get("title", ""), artist=artist,
                       year=(body.get("date") or "")[:4], genre="", track_count=0,
                       artwork=musicbrainz.cover_url(mbid, 500), explicit=False)
    songs: list[StoreSong] = []
    for medium in body.get("media") or []:
        disc = int(medium.get("position") or 1)
        for position, entry in enumerate(medium.get("tracks") or [], start=1):
            recording = entry.get("recording") or {}
            title = recording.get("title") or entry.get("title") or ""
            if not title or not recording.get("id"):
                continue
            number = str(entry.get("number") or "").strip()
            songs.append(StoreSong(
                id=f"mb:{recording['id']}", title=title, artist=musicbrainz.artists(recording) or artist,
                album=album.title, album_artist=artist, album_id=album.id,
                track_number=int(number) if number.isdigit() else position, disc_number=disc,
                duration_ms=int(recording.get("length") or entry.get("length") or 0),
                release_date=(body.get("date") or "")[:10], genre="", artwork=album.artwork, explicit=False,
            ))
    album.track_count = len(songs)
    return album, songs


# --- both -----------------------------------------------------------------------------------------


def _merge(first: list, second: list, key) -> list:
    seen = {key(item) for item in first}
    return first + [item for item in second if key(item) not in seen]


def _song_key(song: StoreSong) -> tuple[str, str]:
    artists = split_artists(song.artist)
    return normalize(artists[0] if artists else song.artist), core_title(song.title)


def _album_key(album: StoreAlbum) -> tuple[str, str]:
    return normalize(album.artist), core_title(album.title)


SEARCH_LIMIT = 100  # Apple takes up to 200; 50 left out real songs an artist has (many are covers or live)


def search_songs(term: str, where: str | None = None, session=None, limit: int = SEARCH_LIMIT) -> list[StoreSong]:
    """Songs from Apple's catalogue (your country), or MusicBrainz's if Apple has none."""
    found, errors = [], []
    for search in (lambda: apple_songs(term, country(where), session, limit),
                   lambda: musicbrainz_songs(term, session, min(limit, 25))):
        try:
            found = _merge(found, search(), _song_key)
        except StoreError as error:
            errors.append(error)
        if found:
            break
    if not found and errors:
        raise errors[0]
    return found


def search_youtube(term: str, search=None) -> list[StoreSong]:
    """YouTube Music songs first, followed by videos, preserving the chosen recording."""
    from synclassic.matcher import Matcher, candidate_from_result

    search = search or Matcher().search
    songs, seen = [], set()
    for kind in ("songs", "videos"):
        for raw in search(term, kind):
            candidate = candidate_from_result(raw)
            if not candidate or candidate.video_id in seen:
                continue
            seen.add(candidate.video_id)
            title = candidate.title
            if " - " in title:  # "Artist - Song" on a channel of that artist: the song's name is the rest
                first, rest = title.split(" - ", 1)
                if rest.strip() and any(normalize(first) == normalize(a) for a in candidate.artists):
                    title = rest.strip()
            songs.append(StoreSong(
                id=f"yt:{candidate.video_id}", title=title,
                artist=", ".join(candidate.artists), album=candidate.album, album_artist="", album_id="",
                track_number=0, disc_number=0, duration_ms=(candidate.duration_s or 0) * 1000,
                release_date="", genre="", artwork=candidate.thumbnail or "", explicit=bool(candidate.explicit),
                youtube_kind="video" if kind == "videos" else "song",
            ))
    return songs


def search_albums(term: str, where: str | None = None, session=None, limit: int = SEARCH_LIMIT) -> list[StoreAlbum]:
    """Albums from Apple's catalogue (your country), or MusicBrainz's if Apple has none."""
    found, errors = [], []
    for search in (lambda: apple_albums(term, country(where), session, limit),
                   lambda: musicbrainz_albums(term, session, min(limit, 25))):
        try:
            found = _merge(found, search(), _album_key)
        except StoreError as error:
            errors.append(error)
        if found:
            break
    if not found and errors:
        raise errors[0]
    return found


def album_tracks(album_id, where: str | None = None, session=None) -> tuple[StoreAlbum, list[StoreSong]]:
    album_id = str(album_id)
    if album_id.startswith("mb:"):
        return musicbrainz_album(album_id[3:], session)
    return apple_album(album_id if album_id.startswith("it:") else f"it:{album_id}", country(where), session)


def to_track(song: StoreSong) -> Track:
    return Track(
        title=song.title, artists=split_artists(song.artist) or [song.artist], album=song.album,
        album_artist=song.album_artist, duration_ms=song.duration_ms or None, track_number=song.track_number or None,
        disc_number=song.disc_number or None, release_date=song.release_date, explicit=song.explicit,
        cover_url=song.artwork or None, genre=song.genre,
        youtube_id=song.id[3:] if song.id.startswith("yt:") else None,
    )


def read_album(ref: str, where: str | None = None, session=None) -> SourcePlaylist:
    """A gotten album's songs (ref: "itunes:album:<id>" or "musicbrainz:album:<id>")."""
    source, _, number = ref.split(":", 2)
    if source == "deezer":  # Gotten before Deezer closed its public API
        raise StoreError("This album came from Deezer's catalogue, which can't be read any more because Deezer is "
                         "closing its public API (January 2027). Remove it from Synclassic and Get it again from "
                         "Find Music (Apple Music, MusicBrainz or YouTube has it).")
    album, songs = album_tracks(f"{'mb' if source == 'musicbrainz' else 'it'}:{number}", where, session)
    return SourcePlaylist(album.name, [to_track(s) for s in songs], cover_url=album.artwork)


def album_ref(album: StoreAlbum) -> str:
    source, number = album.id.split(":", 1)
    return f"{'musicbrainz' if source == 'mb' else 'itunes'}:album:{number}"


# --- getting them -------------------------------------------------------------------------------------


def get_album(library, album: StoreAlbum, songs: list[StoreSong]):
    """Add an album to the library as its own collection. Returns the library playlist."""
    from synclassic.sources import SourceSpec
    from synclassic.update import apply_source

    spec = SourceSpec(ALBUM_KIND, album_ref(album))
    playlist = library.playlist_by_spec(spec) or library.add_playlist(library.unique_name(album.name), spec)
    apply_source(library, playlist, SourcePlaylist(album.name, [to_track(s) for s in songs], cover_url=album.artwork))
    return playlist


def get_song(library, song: StoreSong):
    """Add one song to "Songs I Got". Returns the library playlist."""
    from synclassic.sources import SourceSpec

    spec = SourceSpec(SONGS_KIND, "store:songs")
    playlist = library.playlist_by_spec(spec) or library.add_playlist(library.unique_name(SONGS_NAME), spec)
    track_id = library.upsert_track(to_track(song))
    ids = library.playlist_track_ids(playlist)
    if track_id not in ids:
        library.set_playlist_tracks(playlist, ids + [track_id])
    return playlist
