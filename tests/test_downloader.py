"""Downloads: options, plain errors, and a browser sign-in that isn't on this Mac."""

import pathlib
from dataclasses import replace

import pytest

from synclassic import config, downloader


def settings(**changes):
    base = replace(config.Settings(), music_dir="/tmp/music", download_pause=0)
    return replace(base, **changes)


def test_the_browser_is_only_asked_for_when_one_is_chosen(tmp_path):
    assert downloader._ydl_options(settings(cookies_from_browser="safari"), tmp_path)["cookiesfrombrowser"] == ("safari",)
    assert "cookiesfrombrowser" not in downloader._ydl_options(settings(), tmp_path)


def test_a_browser_that_isnt_here_still_downloads(tmp_path, monkeypatch):
    import yt_dlp

    asked = []

    def extract(video_id, options):
        asked.append(options.get("cookiesfrombrowser"))
        if "cookiesfrombrowser" in options:  # what yt-dlp says when Edge (say) isn't installed
            raise yt_dlp.utils.DownloadError(
                'ERROR: could not find edge cookies database in "/Users/x/Library/Application Support/Microsoft Edge"')
        produced = pathlib.Path(options["outtmpl"].replace("%(id)s", video_id).replace("%(ext)s", "m4a"))
        produced.write_bytes(b"audio")
        return {"acodec": "mp4a.40.2", "abr": 128}

    monkeypatch.setattr(downloader, "_extract", extract)
    result = downloader.download("vid", tmp_path / "Song", settings(cookies_from_browser="edge"))
    assert result.path == tmp_path / "Song.m4a" and result.path.read_bytes() == b"audio"
    assert asked == [("edge",), None]  # asked with the sign-in, then again without it
    assert "Edge" in result.note and "Settings" in result.note


def test_a_failed_download_without_the_sign_in_reads_plainly(tmp_path, monkeypatch):
    import yt_dlp

    def extract(video_id, options):
        raise yt_dlp.utils.DownloadError("ERROR: Video unavailable")

    monkeypatch.setattr(downloader, "_extract", extract)
    with pytest.raises(downloader.DownloadError, match="isn't available on YouTube"):
        downloader.download("vid", tmp_path / "Song", settings(cookies_from_browser="edge"))
    assert "YouTube sign-in" in downloader._friendly_error('ERROR: could not find edge cookies database in "/x"')


def test_helium_cookies_are_written_for_yt_dlp(tmp_path, monkeypatch):
    from synclassic import ytcookies

    monkeypatch.setattr(ytcookies, "helium_cookies", lambda: [
        (".youtube.com", "SID", "abc", "/", 13_500_000_000_000_000, True, True)])
    options = downloader._ydl_options(settings(cookies_from_browser="helium"), tmp_path)
    cookie_file = pathlib.Path(options["cookiefile"])
    assert cookie_file.is_file() and "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t" in cookie_file.read_text()
    assert "cookiesfrombrowser" not in options
    assert downloader._ydl_options(settings(cookies_from_browser="safari"), tmp_path)["cookiesfrombrowser"] == ("safari",)


def test_a_helium_that_cannot_be_read_still_downloads(tmp_path, monkeypatch):
    from synclassic import ytcookies

    def broken():
        raise ytcookies.CookiesUnavailable("no keychain entry")

    monkeypatch.setattr(ytcookies, "helium_cookies", broken)
    options = downloader._ydl_options(settings(cookies_from_browser="helium"), tmp_path)
    assert "cookiefile" not in options and "cookiesfrombrowser" not in options


def test_netscape_cookie_file(tmp_path):
    from synclassic.ytcookies import write_netscape

    path = tmp_path / "c.txt"
    write_netscape([(".youtube.com", "SID", "abc", "/", 0, True, False), ("x.com", "empty", "", "/", 0, False, False)], path)
    lines = [line for line in path.read_text().splitlines() if not line.startswith("# ")]
    assert lines[-1].split("\t") == [".youtube.com", "TRUE", "/", "TRUE", "0", "SID", "abc"]
    assert len(lines) == 1  # an empty cookie is left out
