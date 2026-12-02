"""Playlists from Deezer, YouTube Music and SoundCloud (answers faked: tests never use the network)."""

import pytest

from synclassic import config
from synclassic.library import Library
from synclassic.sources import SourceError, SourceSpec, read_source, specs_from_input, streaming
from synclassic.update import add_inputs


@pytest.mark.parametrize("text, expected", [
    ("https://www.deezer.com/en/playlist/3155776842", ("deezer", "https://www.deezer.com/playlist/3155776842")),
    ("https://deezer.com/album/302127?utm=x", ("deezer", "https://www.deezer.com/album/302127")),
    ("https://www.deezer.com/fr-fr/track/3135556", ("deezer", "https://www.deezer.com/track/3135556")),
    ("https://music.youtube.com/playlist?list=OLAK5uy_abc&si=xyz", ("youtube", "https://music.youtube.com/playlist?list=OLAK5uy_abc")),
    ("https://music.youtube.com/watch?v=FGBhQbmPwH8&list=RDAMVM", ("youtube", "https://music.youtube.com/playlist?list=RDAMVM")),
    ("https://www.youtube.com/watch?v=FGBhQbmPwH8", ("youtube", "https://www.youtube.com/watch?v=FGBhQbmPwH8")),
    ("https://youtu.be/FGBhQbmPwH8?si=1", ("youtube", "https://www.youtube.com/watch?v=FGBhQbmPwH8")),
    ("https://music.youtube.com/browse/MPREb_abc", ("youtube", "https://music.youtube.com/browse/MPREb_abc")),
    ("https://soundcloud.com/band/sets/the-ep?si=1", ("soundcloud", "https://soundcloud.com/band/sets/the-ep")),
    ("https://m.soundcloud.com/band/a-song", ("soundcloud", "https://soundcloud.com/band/a-song")),
    ("https://www.youtube.com/@channel", None),
    ("https://tidal.com/browse/playlist/abc", None),
    ("not a link", None),
])
def test_links_are_recognised(text, expected):
    assert streaming.parse_link(text) == expected


def test_share_links_are_followed():
    assert streaming.parse_link("https://link.deezer.com/s/30abc",
                                resolve=lambda url: "https://www.deezer.com/en/playlist/42?host=1") == (
        "deezer", "https://www.deezer.com/playlist/42")
    assert streaming.parse_link("https://on.soundcloud.com/xyz", resolve=lambda url: url) is None  # went nowhere


def deezer_answers(url):
    pages = {
        "https://api.deezer.com/playlist/42": {
            "title": "Road Trip", "picture_xl": "https://cover/xl.jpg", "nb_tracks": 3,
            "tracks": {"data": [
                {"title": "One More Time", "duration": 320, "artist": {"name": "Daft Punk"},
                 "album": {"title": "Discovery", "cover_xl": "https://cover/d.jpg"}, "explicit_lyrics": False},
                {"title": "Get Lucky", "duration": 369, "artist": {"name": "Daft Punk"},
                 "album": {"title": "Random Access Memories"}},
            ], "next": "https://api.deezer.com/playlist/42/tracks?index=2"}},
        "https://api.deezer.com/playlist/42/tracks?index=2": {"data": [
            {"title": "Digital Love", "duration": 301, "artist": {"name": "Daft Punk"}, "album": {"title": "Discovery"}},
        ]},
        "https://api.deezer.com/album/7": {
            "title": "Discovery", "cover_xl": "https://cover/d.jpg", "release_date": "2001-03-12",
            "artist": {"name": "Daft Punk"}, "nb_tracks": 1,
            "tracks": {"data": [{"title": "Aerodynamic", "duration": 212, "artist": {"name": "Daft Punk"}}]}},
    }
    if url not in pages:
        raise streaming.StreamingError("Deezer says that playlist or album doesn't exist, or it's private.")
    return pages[url]


def test_a_deezer_playlist_is_read_in_full():
    playlist = streaming.read("deezer", "https://www.deezer.com/playlist/42", get_json=deezer_answers)
    assert playlist.name == "Road Trip" and playlist.cover_url == "https://cover/xl.jpg"
    assert [t.display() for t in playlist.tracks] == ["Daft Punk - One More Time", "Daft Punk - Get Lucky",
                                                      "Daft Punk - Digital Love"]
    assert playlist.tracks[0].duration_ms == 320_000 and playlist.tracks[0].album == "Discovery"
    assert not playlist.truncated

    album = streaming.read("deezer", "https://www.deezer.com/album/7", get_json=deezer_answers)
    (song,) = album.tracks
    assert (song.album, song.album_artist, song.year, song.cover_url) == ("Discovery", "Daft Punk", "2001",
                                                                          "https://cover/d.jpg")
    with pytest.raises(streaming.StreamingError, match="private"):
        streaming.read("deezer", "https://www.deezer.com/playlist/1", get_json=deezer_answers)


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


def test_add_a_deezer_link_like_a_spotify_one(monkeypatch):
    monkeypatch.setattr(streaming, "_get_json", deezer_answers)
    assert specs_from_input("https://www.deezer.com/us/playlist/42") == [
        SourceSpec("deezer", "https://www.deezer.com/playlist/42")]
    with pytest.raises(SourceError, match="Deezer, YouTube Music or SoundCloud"):
        specs_from_input("https://tidal.com/browse/playlist/abc")
    library = Library(config.app_dir() / "library.db")
    (playlist,) = add_inputs(library, ["https://www.deezer.com/playlist/42"], None, None, lambda s: None)
    assert playlist.name == "Road Trip" and playlist.spec.describe() == "Deezer: https://www.deezer.com/playlist/42"
    assert [i.status for i in library.playlist_tracks(playlist)] == ["pending"] * 3  # found on YouTube next
    with pytest.raises(SourceError, match="private"):
        read_source(SourceSpec("deezer", "https://www.deezer.com/playlist/1"), None)
