"""Playlists from YouTube Music and SoundCloud (answers faked: tests never use the network)."""

import pytest

from synclassic import config
from synclassic.library import Library
from synclassic.sources import SourceError, SourceSpec, read_source, specs_from_input, streaming
from synclassic.update import add_inputs


@pytest.mark.parametrize("text, expected", [
    ("https://music.youtube.com/playlist?list=OLAK5uy_abc&si=xyz", ("youtube", "https://music.youtube.com/playlist?list=OLAK5uy_abc")),
    ("https://music.youtube.com/watch?v=FGBhQbmPwH8&list=RDAMVM", ("youtube", "https://music.youtube.com/playlist?list=RDAMVM")),
    ("https://www.youtube.com/watch?v=FGBhQbmPwH8", ("youtube", "https://www.youtube.com/watch?v=FGBhQbmPwH8")),
    ("https://youtu.be/FGBhQbmPwH8?si=1", ("youtube", "https://www.youtube.com/watch?v=FGBhQbmPwH8")),
    ("https://music.youtube.com/browse/MPREb_abc", ("youtube", "https://music.youtube.com/browse/MPREb_abc")),
    ("https://soundcloud.com/band/sets/the-ep?si=1", ("soundcloud", "https://soundcloud.com/band/sets/the-ep")),
    ("https://m.soundcloud.com/band/a-song", ("soundcloud", "https://soundcloud.com/band/a-song")),
    ("https://www.deezer.com/en/playlist/3155776842", None),  # Deezer links aren't read any more
    ("https://www.youtube.com/@channel", None),
    ("https://tidal.com/browse/playlist/abc", None),
    ("not a link", None),
])
def test_links_are_recognised(text, expected):
    assert streaming.parse_link(text) == expected


def test_share_links_are_followed():
    assert streaming.parse_link("https://on.soundcloud.com/xyz",
                                resolve=lambda url: "https://soundcloud.com/band/sets/ep") == (
        "soundcloud", "https://soundcloud.com/band/sets/ep")
    assert streaming.parse_link("https://on.soundcloud.com/xyz", resolve=lambda url: url) is None  # went nowhere


def test_a_deezer_link_says_why_it_isnt_read():
    with pytest.raises(SourceError, match="Deezer links aren't read any more"):
        specs_from_input("https://www.deezer.com/us/playlist/42")
    # One added before Deezer closed its API: still in the library, and says so when it's updated.
    old = SourceSpec("deezer", "https://www.deezer.com/playlist/42")
    assert old.describe() == ("Deezer (not read any more: Deezer is closing its public API): "
                              "https://www.deezer.com/playlist/42")
    with pytest.raises(SourceError, match="came from a Deezer link"):
        read_source(old, None)


def test_youtube_and_soundcloud_songs_get_clean_names():
    def extract(url, flat):
        if url == "https://music.youtube.com/playlist?list=X":
            return {"title": "Album - Discovery", "entries": [
                {"title": "One More Time", "channel": "Daft Punk - Topic", "duration": 321},
                {"title": "Daft Punk - Digital Love (Official Video)", "channel": "DaftPunkVEVO", "duration": 301},
                {"title": "[Private video]", "duration": None},
                None,
            ]}
        if url == "https://soundcloud.com/band/sets/ep":
            return {"title": "The EP", "entries": [{"url": "https://soundcloud.com/band/one"},
                                                   {"url": "https://soundcloud.com/band/gone"}]}
        if url == "https://soundcloud.com/band/one":
            return {"title": "The Band - Song One", "track": "The Band - Song One", "uploader": "The Band",
                    "extractor": "soundcloud", "duration": 30.0}
        raise streaming.StreamingError("HTTP Error 404: Not Found")

    youtube = streaming.read("youtube", "https://music.youtube.com/playlist?list=X", extract=extract)
    assert youtube.name == "Discovery"
    assert [t.display() for t in youtube.tracks] == ["Daft Punk - One More Time", "Daft Punk - Digital Love"]
    assert youtube.tracks[0].duration_ms == 321_000
    assert youtube.note == "2 songs couldn't be read (private or removed)."

    soundcloud = streaming.read("soundcloud", "https://soundcloud.com/band/sets/ep", extract=extract)
    (song,) = soundcloud.tracks
    assert song.display() == "The Band - Song One"
    assert song.duration_ms is None  # a 30-second preview: the real length is unknown
    assert soundcloud.note == "1 song couldn't be read (private or removed)."


def test_add_a_youtube_link_like_a_spotify_one(monkeypatch):
    monkeypatch.setattr(streaming, "_extract", lambda url, flat: {"title": "Road Trip", "entries": [
        {"title": "One More Time", "channel": "Daft Punk - Topic", "duration": 320},
        {"title": "Digital Love", "channel": "Daft Punk - Topic", "duration": 301}]})
    assert specs_from_input("https://music.youtube.com/playlist?list=PL42") == [
        SourceSpec("youtube", "https://music.youtube.com/playlist?list=PL42")]
    with pytest.raises(SourceError, match="Spotify, YouTube Music or SoundCloud"):
        specs_from_input("https://tidal.com/browse/playlist/abc")
    library = Library(config.app_dir() / "library.db")
    (playlist,) = add_inputs(library, ["https://music.youtube.com/playlist?list=PL42"], None, None, lambda s: None)
    assert playlist.name == "Road Trip" and playlist.spec.describe() == (
        "YouTube Music: https://music.youtube.com/playlist?list=PL42")
    assert [i.status for i in library.playlist_tracks(playlist)] == ["pending"] * 2  # found on YouTube next


def test_a_private_youtube_playlist_says_how_to_read_it():
    def extract(url, flat):
        raise streaming.StreamingError("The playlist does not exist.")

    with pytest.raises(streaming.StreamingError, match="YouTube sign-in from"):
        streaming.read("youtube", "https://music.youtube.com/playlist?list=PLpriv", extract=extract)


def test_youtube_links_use_the_sign_in_browser_when_one_is_chosen(monkeypatch):
    from synclassic import config

    calls = []

    def fake(url, flat, cookies):
        calls.append(cookies)
        if cookies.get("cookiesfrombrowser") == ("edge",):
            raise streaming.StreamingError('could not find edge cookies database in "/x"')  # that browser isn't here
        return {"title": "T", "entries": []}

    monkeypatch.setattr(streaming, "_extract_with", fake)
    settings = config.load_settings()
    settings.cookies_from_browser = "safari"
    config.save_settings(settings)
    assert streaming._extract("https://music.youtube.com/playlist?list=PL1")["title"] == "T"
    assert calls == [{"cookiesfrombrowser": ("safari",)}]  # the sign-in browser was used to read it
    calls.clear()
    settings.cookies_from_browser = "edge"
    config.save_settings(settings)
    assert streaming._extract("https://music.youtube.com/playlist?list=PL1")["title"] == "T"
    assert calls == [{"cookiesfrombrowser": ("edge",)}, {}]  # tried with the browser, then without it
