"""Playlists from Deezer, YouTube Music (and YouTube) and SoundCloud.

Only services that can be read without scraping a web page are here, so they keep working when
a site changes its look:

- Deezer: its official public API (api.deezer.com). Public playlists and albums, no login.
- YouTube Music / YouTube and SoundCloud: read with yt-dlp, which Synclassic already uses to
  download songs and which is kept up to date for these sites.

Each song is then found and downloaded like a Spotify song (matched on YouTube Music by artist,
title and length). Tidal and Apple Music aren't here: see the README ("Other music services").
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable

import requests

from synclassic.models import SourcePlaylist, Track
from synclassic.textnorm import normalize, split_artists

KINDS = ("deezer", "youtube", "soundcloud")
NAMES = {"deezer": "Deezer", "youtube": "YouTube Music", "soundcloud": "SoundCloud"}
USER_AGENT = "Synclassic (playlist reader)"
DEEZER_API = "https://api.deezer.com"
_DEEZER = re.compile(r"deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(playlist|album|track)/(\d+)", re.IGNORECASE)
_SHORT = ("link.deezer.com", "deezer.page.link", "on.soundcloud.com")
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
# Words in brackets on YouTube titles that aren't part of the song's name.
_NOISE = re.compile(r"\s*[(\[][^)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|hd|hq|4k|mv|m/v)\b[^)\]]*[)\]]",
                    re.IGNORECASE)


class StreamingError(RuntimeError):
    pass


def parse_link(text: str, resolve: Callable[[str], str] | None = None) -> tuple[str, str] | None:
    """(kind, link) for a Deezer, YouTube or SoundCloud playlist, album or song link; None otherwise.
    Short share links are followed to the real one (`resolve`)."""
    text = text.strip()
    if not text.startswith(("http://", "https://")):
        return None
    url = urllib.parse.urlsplit(text)
    host = url.netloc.lower().split(":")[0]
    if host in _SHORT:
        try:
            text = (resolve or _follow)(text)
        except requests.RequestException as error:
            raise StreamingError(f"Couldn't open the share link: {error}") from error
        if urllib.parse.urlsplit(text).netloc.lower() in _SHORT:
            return None
        return parse_link(text, resolve)
    found = _DEEZER.search(text) if host.endswith("deezer.com") else None
    if found:
        return "deezer", f"https://www.deezer.com/{found.group(1).lower()}/{found.group(2)}"
    if host in _YOUTUBE_HOSTS:
        query = urllib.parse.parse_qs(url.query)
        music = host == "music.youtube.com"
        base = "https://music.youtube.com" if music else "https://www.youtube.com"
        if query.get("list"):
            return "youtube", f"{base}/playlist?list={query['list'][0]}"
        if music and url.path.startswith("/browse/"):  # an album
            return "youtube", f"{base}{url.path}"
        video = query.get("v", [""])[0] or (url.path.strip("/") if host == "youtu.be" else "")
        if video:
            return "youtube", f"{base}/watch?v={video}"
        return None
    if host in ("soundcloud.com", "www.soundcloud.com", "m.soundcloud.com"):
        parts = [p for p in url.path.split("/") if p]
        if len(parts) >= 2:  # user/track or user/sets/name
            return "soundcloud", "https://soundcloud.com/" + "/".join(parts[:3] if parts[1] == "sets" else parts[:2])
    return None


def _follow(url: str) -> str:
    return requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20, allow_redirects=True).url


def read(kind: str, link: str, get_json=None, extract=None) -> SourcePlaylist:
    if kind == "deezer":
        return read_deezer(link, get_json or _get_json)
    if kind in ("youtube", "soundcloud"):
        return read_with_ytdlp(kind, link, extract or _extract)
    raise StreamingError(f"Unknown service {kind}")


# --- Deezer ------------------------------------------------------------------------------------

def _get_json(url: str) -> dict:
    try:
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as error:
        raise StreamingError(f"Couldn't reach Deezer: {error}") from error
    if isinstance(data, dict) and data.get("error"):
        message = data["error"].get("message", "")
        if data["error"].get("code") == 800:  # "no data"
            raise StreamingError("Deezer says that playlist or album doesn't exist, or it's private.")
        raise StreamingError(f"Deezer: {message or data['error']}")
    return data


def _deezer_track(item: dict, album: dict | None = None) -> Track:
    album = item.get("album") or album or {}
    artist = (item.get("artist") or {}).get("name", "")
    contributors = [c.get("name", "") for c in item.get("contributors") or [] if c.get("name")]
    track = Track(
        title=item.get("title") or item.get("title_short") or "",
        artists=contributors or split_artists(artist) or ([artist] if artist else []),
        album=album.get("title", ""),
        duration_ms=int(item["duration"]) * 1000 if item.get("duration") else None,
        isrc=item.get("isrc") or None,
        track_number=item.get("track_position"),
        disc_number=item.get("disk_number"),
        explicit=item.get("explicit_lyrics"),
        cover_url=album.get("cover_xl") or album.get("cover_big"),
    )
    track.release_date = item.get("release_date") or album.get("release_date") or ""
    return track


def read_deezer(link: str, get_json) -> SourcePlaylist:
    kind, number = _DEEZER.search(link).groups()  # type: ignore[union-attr]
    data = get_json(f"{DEEZER_API}/{kind}/{number}")
    if kind == "track":
        track = _deezer_track(data)
        return SourcePlaylist(name=track.display(), tracks=[track], cover_url=track.cover_url)
    items = list((data.get("tracks") or {}).get("data") or [])
    following = (data.get("tracks") or {}).get("next")
    while following:  # long playlists come in pages
        page = get_json(following)
        items += page.get("data") or []
        following = page.get("next")
    album = data if kind == "album" else None
    tracks = [_deezer_track(item, album) for item in items if item.get("title")]
    if album is not None:
        artist = (data.get("artist") or {}).get("name", "")
        for track in tracks:
            track.album_artist = artist
    cover = data.get("picture_xl") or data.get("cover_xl")
    total = data.get("nb_tracks")
    playlist = SourcePlaylist(name=data.get("title") or "Deezer playlist", tracks=tracks, cover_url=cover)
    if total and total > len(tracks):
        playlist.truncated = True
        playlist.note = f"Deezer gave {len(tracks)} of the {total} songs (the rest aren't available)."
    return playlist


# --- YouTube Music / YouTube and SoundCloud (yt-dlp) -------------------------------------------

def _extract(url: str, flat: bool = True) -> dict:
    import yt_dlp

    class Quiet:  # errors come back as StreamingError, in plain words, instead of being printed
        def debug(self, message):
            pass

        warning = error = info = debug

    options = {"quiet": True, "no_warnings": True, "skip_download": True, "noprogress": True, "logger": Quiet(),
               "extract_flat": "in_playlist" if flat else False}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            # A playlist is read flat (each song as listed); a single song without its formats.
            return ydl.extract_info(url, download=False, process=flat) or {}
    except yt_dlp.utils.DownloadError as error:
        message = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?", "", str(error))
        raise StreamingError(message or "Couldn't read that link.") from error


def _clean_artist(name: str) -> str:
    name = re.sub(r"\s*-\s*Topic$", "", name or "").strip()
    return re.sub(r"(?i)\s*(VEVO|Official)$", "", name).strip()


def song_from(entry: dict) -> Track:
    """A song from what YouTube or SoundCloud says about a video or track."""
    title = _NOISE.sub("", entry.get("track") or entry.get("title") or "").strip()
    artists = [a for a in entry.get("artists") or [] if a]
    if not artists and entry.get("artist"):
        artists = split_artists(entry["artist"])
    uploader = _clean_artist(entry.get("channel") or entry.get("uploader") or "")
    if " - " in title:  # "Artist - Song"
        artist, rest = (part.strip() for part in title.split(" - ", 1))
        named = {normalize(a) for a in artists} | {normalize(uploader)}
        if not artists or normalize(artist) in named:
            title, artists = rest, artists or split_artists(artist) or [artist]
    if not artists:
        artists = [uploader] if uploader else []
    duration = entry.get("duration")
    if duration and 29 <= duration <= 31 and "soundcloud" in (entry.get("extractor") or entry.get("ie_key") or "").lower():
        duration = None  # only SoundCloud's 30-second preview: the song's real length is unknown
    track = Track(title=title or "Unknown", artists=artists or ["Unknown Artist"], album=entry.get("album") or "",
                  duration_ms=int(duration * 1000) if duration else None)
    track.genre = entry.get("genre") or ""
    track.release_date = str(entry.get("release_year") or "")
    return track


def read_with_ytdlp(kind: str, link: str, extract) -> SourcePlaylist:
    info = extract(link, True)
    entries = info.get("entries")
    if entries is None:  # a single song
        track = song_from(info)
        return SourcePlaylist(name=track.display(), tracks=[track], cover_url=info.get("thumbnail"))
    tracks, skipped = [], 0
    for entry in entries:
        if not entry:
            skipped += 1
            continue
        if not entry.get("title") and entry.get("url"):  # only a link (SoundCloud): read that song
            try:
                entry = extract(entry["url"], False)
            except StreamingError:
                skipped += 1
                continue
        if entry.get("title") in ("[Private video]", "[Deleted video]"):
            skipped += 1
            continue
        tracks.append(song_from(entry))
    name = re.sub(r"^Album - ", "", info.get("title") or f"{NAMES[kind]} playlist")
    playlist = SourcePlaylist(name=name, tracks=tracks, cover_url=info.get("thumbnail"))
    if skipped:
        playlist.note = f"{skipped} song{'s' if skipped != 1 else ''} couldn't be read (private or removed)."
    return playlist
