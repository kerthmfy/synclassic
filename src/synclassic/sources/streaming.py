"""Playlists from YouTube Music (and YouTube) and SoundCloud.

Both are read with yt-dlp, which Synclassic already uses to download songs and which is kept up
to date for these sites. YouTube links also use the browser chosen for YouTube sign-in (Settings),
so your own private and unlisted playlists, and Liked Music, can be read. (Deezer links used to be
read from its public API; Deezer is closing that API, so playlists added from a Deezer link are no
longer updated.)

Each song is then found and downloaded like a Spotify song (matched on YouTube Music by artist,
title and length). Tidal and Apple Music aren't here: see GUIDE.md ("Other music services").
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable

import requests

from synclassic.models import SourcePlaylist, Track
from synclassic.textnorm import normalize, split_artists

KINDS = ("youtube", "soundcloud")
NAMES = {"youtube": "YouTube Music", "soundcloud": "SoundCloud"}
USER_AGENT = "Synclassic (playlist reader)"
_SHORT = ("on.soundcloud.com",)
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
# Words in brackets on YouTube titles that aren't part of the song's name.
_NOISE = re.compile(r"\s*[(\[][^)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|hd|hq|4k|mv|m/v)\b[^)\]]*[)\]]",
                    re.IGNORECASE)


class StreamingError(RuntimeError):
    pass


def parse_link(text: str, resolve: Callable[[str], str] | None = None) -> tuple[str, str] | None:
    """(kind, link) for a YouTube or SoundCloud playlist, album or song link; None otherwise.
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


def read(kind: str, link: str, extract=None) -> SourcePlaylist:
    if kind in ("youtube", "soundcloud"):
        return read_with_ytdlp(kind, link, extract or _extract)
    raise StreamingError(f"Unknown service {kind}")


# --- YouTube Music / YouTube and SoundCloud (yt-dlp) -------------------------------------------

def _extract(url: str, flat: bool = True) -> dict:
    """Read a link with yt-dlp, with the YouTube sign-in browser when one is chosen (so your own
    private and unlisted playlists, and Liked Music, can be read); if that browser isn't on this
    Mac, without it."""
    import pathlib
    import tempfile

    from synclassic import ytcookies
    from synclassic.config import load_settings
    from synclassic.downloader import COOKIES_MISSING

    with tempfile.TemporaryDirectory(prefix="synclassic-") as tmp:
        try:
            cookies = ytcookies.cookie_options(load_settings().cookies_from_browser, pathlib.Path(tmp))
        except ytcookies.CookiesUnavailable:
            cookies = {}
        try:
            return _extract_with(url, flat, cookies)
        except StreamingError as error:
            if cookies and COOKIES_MISSING in str(error).lower():
                return _extract_with(url, flat, {})
            raise


def _extract_with(url: str, flat: bool, cookies: dict | None) -> dict:
    import yt_dlp

    class Quiet:  # errors come back as StreamingError, in plain words, instead of being printed
        def debug(self, message):
            pass

        warning = error = info = debug

    options = {"quiet": True, "no_warnings": True, "skip_download": True, "noprogress": True, "logger": Quiet(),
               "extract_flat": "in_playlist" if flat else False}
    if cookies:
        options.update(cookies)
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
    try:
        info = extract(link, True)
    except StreamingError as error:
        lowered = str(error).lower()
        if kind == "youtube" and ("private" in lowered or "does not exist" in lowered):
            raise StreamingError("This YouTube playlist is private, or doesn't exist. For your own private playlists "
                                 "or Liked Music, be signed in to YouTube in the browser chosen at Settings → "
                                 "YouTube sign-in from.") from error
        raise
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
