"""Where Synclassic keeps its files, and the user's settings."""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys
from dataclasses import asdict, dataclass, fields

APP_NAME = "Synclassic"


def app_dir() -> pathlib.Path:
    """Folder for settings, the library database and the Spotify login."""
    override = os.environ.get("SYNCLASSIC_HOME")
    if override:
        path = pathlib.Path(override).expanduser()
    elif sys.platform == "darwin":
        path = pathlib.Path.home() / "Library" / "Application Support" / APP_NAME
    elif os.name == "nt":
        path = pathlib.Path(os.environ.get("APPDATA", pathlib.Path.home())) / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or (pathlib.Path.home() / ".config")
        path = pathlib.Path(base) / "synclassic"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_music_dir() -> pathlib.Path:
    return pathlib.Path.home() / "Music" / APP_NAME


@dataclass
class Settings:
    music_dir: str = ""
    # "m4a" (AAC, copied straight from YouTube Music when possible) or "mp3".
    format: str = "m4a"
    # MP3 only: "v0" (best VBR) or "320" (constant 320 kbps).
    mp3_quality: str = "v0"
    # Optional: read YouTube cookies from a browser ("safari", "chrome", "firefox", ...)
    # so YouTube Music Premium members get the 256 kbps AAC stream.
    cookies_from_browser: str = ""
    spotify_client_id: str = ""
    # Seconds to wait between downloads, to stay polite to YouTube.
    download_pause: float = 2.0
    # How many songs download at the same time (1-3). More is faster, but YouTube may slow
    # down or block downloads that come too quickly.
    parallel_downloads: int = 2
    # Read public playlists over 100 songs in full by scrolling Spotify's web page.
    full_playlist_reader: bool = True
    # "artist": Music/Artist/Album/Song.m4a   "playlist": <Playlist>/Artist - Song.m4a
    folder_layout: str = "artist"
    # The visualizer: "milkdrop" (Winamp's MilkDrop presets) or "bars".
    visualizer: str = "milkdrop"
    # Send the iPod's plays to Last.fm after each sync (when connected).
    scrobble_after_sync: bool = True
    # Measure each song's loudness so the iPod's Sound Check plays them at a similar volume.
    sound_check: bool = True
    # Put lyrics (from LRCLIB) inside downloaded songs; the iPod shows them.
    lyrics: bool = True
    # Fill in genre and year (from Apple Music, or MusicBrainz's year) when Spotify doesn't give them.
    song_info: bool = True
    # Don't download songs that are already on the connected iPod (they're synced from there).
    skip_on_ipod: bool = False
    # Run Update & Sync by itself when the iPod is plugged in (like iTunes did).
    sync_on_connect: bool = False
    # Last.fm, for songs played in the app: show them as "Now Playing" and scrobble them right away.
    lastfm_live: bool = True
    # A music note in the macOS menu bar with the current song and controls.
    menu_bar_player: bool = True
    # Also get each song's official music video, converted for the iPod (Videos > Music Videos).
    music_videos: bool = False
    # Find Music searches Apple's catalogue for this country (MusicBrainz and YouTube for what it lacks)
    # (two letters, e.g. PH, GB, JP); empty = this Mac's region.
    store_country: str = ""
    # A chime when a sync finishes.
    sync_sound: bool = True
    # The look: aqua (the original), graphite, dark (Midnight) or auto (dark when macOS is).
    appearance: str = "aqua"
    # Where new songs go: mac, both (this Mac and the iPod right away) or ipod (only the iPod:
    # this Mac's copy is removed once it's safely on the iPod). Each playlist can choose its own.
    download_to: str = "mac"
    # Look for a new version of Synclassic on GitHub once a day (it only tells you).
    check_updates: bool = True
    # The first-run setup assistant has been shown.
    setup_done: bool = False
    # Songs you rate 5 stars on the iPod are "loved" on Last.fm (and un-loved when you lower them).
    lastfm_love: bool = True
    # On-The-Go playlists made on the iPod are also made as private playlists in your Spotify
    # account (when logged in to Spotify).
    otg_to_spotify: bool = True
    # Lossless songs the iPod can't play (FLAC and others) are converted while syncing, to
    # "alac" (Apple Lossless: same sound, bigger) or "aac" (256 kbps: about a fifth of the size).
    lossless_to: str = "alac"
    # AAC that wasn't made by Apple's encoder (YouTube's, Synclassic's downloads in M4A) squeaks on
    # Apple's iPod firmware, so it's re-encoded with Apple's encoder at 256 kbps on its way there.
    apple_aac: bool = True

    @property
    def music_path(self) -> pathlib.Path:
        return pathlib.Path(self.music_dir).expanduser() if self.music_dir else default_music_dir()

    def owns(self, path: str | pathlib.Path) -> bool:
        """The file is in Synclassic's music folder. Only those may be deleted or replaced: your own
        music elsewhere (a music folder, an external drive, songs you added) never is."""
        try:
            return pathlib.Path(path).resolve().is_relative_to(self.music_path.resolve())
        except (OSError, ValueError):
            return False


SETTING_HELP = {
    "music_dir": "Folder where songs and playlists are saved (default ~/Music/Synclassic)",
    "format": "m4a or mp3",
    "mp3_quality": "v0 or 320 (only used when format is mp3)",
    "cookies_from_browser": "safari, chrome, firefox, brave, edge, chromium, helium... or empty to turn off",
    "spotify_client_id": "Client ID of your Spotify developer app (set by 'synclassic login')",
    "download_pause": "Seconds to wait between downloads",
    "parallel_downloads": "How many songs download at once: 1, 2 or 3",
    "full_playlist_reader": "on/off: read public playlists over 100 songs from Spotify's web page",
    "folder_layout": "artist (Artist/Album/Song) or playlist (one folder per playlist)",
    "visualizer": "milkdrop (Winamp's MilkDrop presets) or bars",
    "sound_check": "on/off: measure loudness so the iPod's Sound Check evens out volume",
    "lyrics": "on/off: put lyrics (from lrclib.net) inside downloaded songs",
    "song_info": "on/off: fill in genre and year from Apple Music / MusicBrainz",
    "skip_on_ipod": "on/off: don't download songs already on the connected iPod",
    "sync_on_connect": "on/off: Update & Sync by itself when the iPod is plugged in (app open)",
    "music_videos": "on/off: also get official music videos, converted for the iPod",
    "sync_sound": "on/off: a chime when a sync finishes",
    "appearance": "aqua, graphite, dark (Midnight) or auto (dark when macOS is in Dark Mode)",
    "download_to": "mac, both (this Mac and the iPod right away) or ipod (only on the iPod, no copy on this Mac)",
    "check_updates": "on/off: tell me when there's a new version of Synclassic (checks GitHub once a day)",
    "lastfm_love": "on/off: love songs on Last.fm that you rate 5 stars on the iPod",
    "otg_to_spotify": "on/off: make the iPod's On-The-Go playlists in your Spotify account too (needs Spotify login)",
    "store_country": "country of Apple's catalogue in Find Music (e.g. PH, GB, JP); empty = this Mac's region",
    "lossless_to": "alac or aac: what FLAC (and other lossless files the iPod can't play) become when synced",
    "apple_aac": "on/off: re-encode downloaded AAC with Apple's encoder on its way to the iPod "
                 "(YouTube's AAC squeaks on Apple's iPod firmware)",
}


def settings_file() -> pathlib.Path:
    return app_dir() / "settings.json"


def load_settings() -> Settings:
    path = settings_file()
    if not path.is_file():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in raw.items() if k in known})


def save_settings(settings: Settings) -> None:
    path = settings_file()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    tmp.replace(path)


def set_setting(settings: Settings, key: str, value: str) -> None:
    """Validate and apply one setting from text (used by 'synclassic config')."""
    if key not in SETTING_HELP:
        raise ValueError(f"Unknown setting '{key}'. Known settings: {', '.join(SETTING_HELP)}")
    value = value.strip()
    if key == "format":
        value = value.lower()
        if value not in ("m4a", "mp3"):
            raise ValueError("format must be m4a or mp3")
    elif key == "mp3_quality":
        value = value.lower()
        if value not in ("v0", "320"):
            raise ValueError("mp3_quality must be v0 or 320")
    elif key == "download_pause":
        try:
            number = float(value)
        except ValueError:
            raise ValueError("download_pause must be a number of seconds") from None
        if number < 0:
            raise ValueError("download_pause can't be negative")
        setattr(settings, key, number)
        return
    elif key == "parallel_downloads":
        if value not in ("1", "2", "3"):
            raise ValueError("parallel_downloads must be 1, 2 or 3")
        settings.parallel_downloads = int(value)
        return
    elif key == "visualizer":
        value = value.lower()
        if value not in ("milkdrop", "bars"):
            raise ValueError("visualizer must be milkdrop or bars")
    elif key == "download_to":
        value = value.lower()
        if value not in ("mac", "both", "ipod"):
            raise ValueError("download_to must be mac, both or ipod")
    elif key == "appearance":
        value = value.lower()
        if value not in ("aqua", "graphite", "dark", "auto"):
            raise ValueError("appearance must be aqua, graphite, dark or auto")
    elif key == "lossless_to":
        value = value.lower()
        if value not in ("alac", "aac"):
            raise ValueError("lossless_to must be alac (Apple Lossless) or aac")
    elif key == "folder_layout":
        value = value.lower()
        if value not in ("artist", "playlist"):
            raise ValueError("folder_layout must be artist or playlist")
    elif key in ("full_playlist_reader", "sound_check", "lyrics", "song_info", "skip_on_ipod", "sync_on_connect", "music_videos", "sync_sound",
                 "lastfm_love", "otg_to_spotify", "check_updates", "apple_aac"):
        lowered = value.lower()
        if lowered not in ("on", "off", "true", "false", "yes", "no", "1", "0"):
            raise ValueError(f"{key} must be on or off")
        setattr(settings, key, lowered in ("on", "true", "yes", "1"))
        return
    elif key == "store_country":
        value = value.strip().upper()
        if value in ("AUTO", "AUTOMATIC"):
            value = ""
        if value and not re.fullmatch(r"[A-Z]{2}", value):
            raise ValueError("store_country must be a two-letter country code, like PH or GB (or auto)")
    elif key == "music_dir" and value:
        value = str(pathlib.Path(value).expanduser().resolve())
    setattr(settings, key, value)
