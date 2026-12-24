"""Download a YouTube Music recording as M4A (AAC) or MP3."""

from __future__ import annotations

import pathlib
import shutil
import tempfile
from dataclasses import dataclass, replace

from synclassic.config import Settings

# What yt-dlp says when the browser chosen for YouTube sign-in has no cookie database (not installed, never opened).
COOKIES_MISSING = "cookies database"
BROWSERS = {"safari": "Safari", "chrome": "Chrome", "firefox": "Firefox", "brave": "Brave", "edge": "Edge",
            "chromium": "Arc or Chromium", "opera": "Opera", "vivaldi": "Vivaldi", "whale": "Whale"}


class DownloadError(RuntimeError):
    pass


@dataclass
class DownloadResult:
    path: pathlib.Path
    source_codec: str
    source_bitrate: float | None
    converted: bool
    note: str = ""  # worth telling the user: the song came through, but not quite as asked


def check_tools() -> list[str]:
    """Problems that would stop downloads from working, as readable messages."""
    problems = []
    if not shutil.which("ffmpeg"):
        problems.append("ffmpeg is not installed. On a Mac run: brew install ffmpeg")
    if not shutil.which("deno") and not shutil.which("node"):
        problems.append("YouTube needs a JavaScript runtime for downloads. On a Mac run: brew install deno")
    return problems


def _ydl_options(settings: Settings, workdir: pathlib.Path) -> dict:
    fmt = settings.format
    if fmt == "m4a":
        # YouTube Music already serves AAC in M4A: take it as-is (no re-encoding) whenever possible.
        format_selector = "bestaudio[ext=m4a]/bestaudio/best"
        quality = "256"  # only used if the source isn't AAC and must be converted
    else:
        format_selector = "bestaudio/best"
        quality = "0" if settings.mp3_quality == "v0" else "320"
    options = {
        "format": format_selector,
        "outtmpl": str(workdir / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 5,
        "fragment_retries": 5,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": fmt, "preferredquality": quality}],
    }
    js_runtimes = {}
    if shutil.which("deno"):
        js_runtimes["deno"] = {}
    if shutil.which("node"):
        js_runtimes["node"] = {}
    if js_runtimes:
        options["js_runtimes"] = js_runtimes
    cookies = cookies_for(settings.cookies_from_browser)
    if cookies:
        options["cookiesfrombrowser"] = cookies
    return options


def cookies_for(browser: str) -> tuple | None:
    """yt-dlp's `cookiesfrombrowser` for our setting. Helium is Chromium-based and keeps its
    profile in a folder of its own, so Chromium's reader is pointed at it."""
    if not browser:
        return None
    if browser == "helium":
        profile = pathlib.Path.home() / "Library" / "Application Support" / "net.imput.helium"
        return ("chromium", str(profile))
    return (browser,)


def _extract(video_id: str, options: dict) -> dict:
    """Run yt-dlp on one video with these options; returns what it found (and downloaded)."""
    import yt_dlp

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(f"https://music.youtube.com/watch?v={video_id}", download=True) or {}


def download(video_id: str, destination: pathlib.Path, settings: Settings) -> DownloadResult:
    """Download into `destination` (without extension); returns the final file path."""
    import yt_dlp

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="synclassic-") as tmp:
        workdir = pathlib.Path(tmp)
        note = ""
        try:
            info = _extract(video_id, _ydl_options(settings, workdir))
        except yt_dlp.utils.DownloadError as error:
            if not (settings.cookies_from_browser and COOKIES_MISSING in str(error).lower()):
                raise DownloadError(_friendly_error(str(error))) from error
            # The browser chosen for YouTube sign-in isn't on this Mac (or was never opened): try without it.
            try:
                info = _extract(video_id, _ydl_options(replace(settings, cookies_from_browser=""), workdir))
            except yt_dlp.utils.DownloadError as again:
                raise DownloadError(_friendly_error(str(again))) from again
            note = _no_sign_in_note(settings.cookies_from_browser)
        produced = sorted(workdir.glob(f"*.{settings.format}"))
        if not produced:
            raise DownloadError("The download finished but no audio file was produced (is ffmpeg installed?).")
        final = destination.with_suffix(f".{settings.format}")
        shutil.move(str(produced[0]), final)
    codec = (info or {}).get("acodec") or ""
    converted = not (settings.format == "m4a" and codec.startswith("mp4a"))
    return DownloadResult(final, codec, (info or {}).get("abr"), converted, note)


def _no_sign_in_note(browser: str) -> str:
    name = BROWSERS.get(browser, browser.title())
    return (f"Couldn't read {name}'s sign-in (is {name} installed and opened at least once?), so this song was "
            f"downloaded without it. Choose a browser you use in Settings → YouTube sign-in from, or Off.")


def _friendly_error(message: str) -> str:
    text = message.replace("ERROR: ", "").strip()
    lowered = text.lower()
    if "sign in to confirm" in lowered and "bot" in lowered:
        return "YouTube asked to confirm you're not a bot. Wait a while, or set cookies_from_browser."
    if "age" in lowered and ("restricted" in lowered or "confirm your age" in lowered):
        return "Age-restricted on YouTube. Set cookies_from_browser to a browser where you're signed in."
    if COOKIES_MISSING in lowered:
        return ("The browser chosen for YouTube sign-in couldn't be read (is it installed and opened at least once?). "
                "Pick one you use in Settings → YouTube sign-in from, or Off.")
    if "video unavailable" in lowered or "not available" in lowered:
        return "This recording isn't available on YouTube in your country."
    if "403" in lowered:
        return "YouTube refused the download (HTTP 403). Try again later or update: pip install -U yt-dlp"
    return text.splitlines()[0][:300] if text else "Download failed"
