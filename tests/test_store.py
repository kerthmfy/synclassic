"""Find Music: searching the catalogues (Apple by country, then MusicBrainz) and getting songs and albums."""

from types import SimpleNamespace

import pytest

from synclassic import config, update
from synclassic.ipod import itunesdb, sync
from synclassic.library import Library, track_key
from synclassic.sources import musicbrainz, store
from tests.conftest import make_audio
from tests.test_ipod_sync import ipod, read_db  # noqa: F401

ART = "https://is1-ssl.mzstatic.com/image/thumb/Music/abc/source/100x100bb.jpg"
CAA = "https://coverartarchive.org/release/aaaa-bbbb/front-500"

ALBUM_ID = "aaaa-bbbb"
SONG_MBID = "cccc-dddd"


@pytest.fixture(autouse=True)
def fast_musicbrainz(monkeypatch):
    monkeypatch.setattr(musicbrainz, "PAUSE", 0)  # MusicBrainz asks for a second between requests; tests don't wait


def song_json(n, title, album="Discovery", album_id=7):
    return {"wrapperType": "track", "kind": "song", "trackId": 100 + n, "trackName": title, "artistName": "Daft Punk",
            "collectionName": album, "collectionId": album_id, "trackNumber": n, "discNumber": 1,
            "trackTimeMillis": 200_000 + n, "releaseDate": "2001-03-07T08:00:00Z", "primaryGenreName": "Electronic",
            "artworkUrl100": ART, "trackExplicitness": "notExplicit"}


ALBUM = {"wrapperType": "collection", "collectionId": 7, "collectionName": "Discovery", "artistName": "Daft Punk",
         "releaseDate": "2001-03-07T08:00:00Z", "primaryGenreName": "Electronic", "trackCount": 2, "artworkUrl100": ART}

MB_RELEASE = {
    "id": ALBUM_ID, "title": "Homework", "date": "1997-01-20", "artist-credit": [{"name": "Daft Punk"}],
    "media": [{"position": 1, "tracks": [
        {"number": "1", "title": "Daftendirekt", "length": 164_000, "recording": {"id": "r1", "title": "Daftendirekt"}},
        {"number": "2", "title": "WDPK 83.7 FM", "length": 28_000,
         "recording": {"id": "r2", "title": "WDPK 83.7 FM", "artist-credit": [{"name": "Daft Punk"}]}},
    ]}],
}


class Catalogue:
    """Apple's catalogue and MusicBrainz, simulated. `apple=False`: Apple is unreachable."""

    def __init__(self, apple=True, brainz=True):
        self.asked = []
        self.apple = apple
        self.brainz = brainz

    def get(self, url, params=None, timeout=None, headers=None):
        params = dict(params or {})
        self.asked.append((url, params))
        if url.startswith(musicbrainz.BASE):
            if not self.brainz:
                return SimpleNamespace(status_code=503, json=lambda: {})
            if url == f"{musicbrainz.BASE}/recording":
                return SimpleNamespace(status_code=200, json=lambda: {"recordings": [
                    {"id": SONG_MBID, "title": "Revolution 909", "length": 315_000,
                     "artist-credit": [{"name": "Daft Punk"}],
                     "releases": [{"id": ALBUM_ID, "title": "Homework", "date": "1997-01-20"}]}]})
            if url == f"{musicbrainz.BASE}/recording/{SONG_MBID}":
                return SimpleNamespace(status_code=200, json=lambda: {
                    "id": SONG_MBID, "title": "Revolution 909", "length": 315_000,
                    "artist-credit": [{"name": "Daft Punk"}],
                    "releases": [{"id": ALBUM_ID, "title": "Homework", "date": "1997-01-20"}]})
            if url == f"{musicbrainz.BASE}/release":
                return SimpleNamespace(status_code=200, json=lambda: {"releases": [
                    {"id": ALBUM_ID, "title": "Homework", "date": "1997-01-20",
                     "artist-credit": [{"name": "Daft Punk"}], "track-count": 16,
                     "release-group": {"primary-type": "Album"}},
                    {"id": "single-1", "title": "Homework", "date": "1997",
                     "artist-credit": [{"name": "Daft Punk"}], "release-group": {"primary-type": "Single"}},
                ]})
            if url == f"{musicbrainz.BASE}/release/{ALBUM_ID}":
                return SimpleNamespace(status_code=200, json=lambda: MB_RELEASE)
            return SimpleNamespace(status_code=200, json=lambda: {})
        if not self.apple:
            return SimpleNamespace(status_code=503, json=lambda: {})
        if url == store.SEARCH_URL and params["entity"] == "song":
            results = [song_json(1, "One More Time"), song_json(3, "Harder, Better, Faster, Stronger"),
                       {"wrapperType": "track", "kind": "music-video", "trackName": "x"}]
        elif url == store.SEARCH_URL:
            results = [ALBUM, dict(ALBUM, collectionId=8, collectionName="Homework")]
        else:
            results = [ALBUM, song_json(2, "Aerodynamic"), song_json(1, "One More Time")]
        return SimpleNamespace(status_code=200, json=lambda: {"results": results})


def test_apple_is_searched_first_and_musicbrainz_is_not_asked():
    web = Catalogue()
    songs = store.search_songs("daft punk", "PH", web)
    assert [(s.id[:3], s.title) for s in songs] == [("it:", "One More Time"), ("it:", "Harder, Better, Faster, Stronger")]
    assert any(url == store.SEARCH_URL and params["country"] == "PH" and params["limit"] == 100
               for url, params in web.asked)  # 50 left songs out (e.g. IV OF SPADES has more than 47)
    assert not any(url.startswith(musicbrainz.BASE) for url, params in web.asked)

    albums = store.search_albums("daft punk", "PH", web)
    assert [(a.id, a.title) for a in albums] == [("it:7", "Discovery"), ("it:8", "Homework")]
    assert albums[0].artwork.endswith("/1000x1000bb.jpg")
    assert not any(url.startswith(musicbrainz.BASE) for url, params in web.asked)


def test_musicbrainz_is_the_fallback_when_apple_has_nothing():
    web = Catalogue(apple=False)
    (song,) = store.search_songs("daft punk", "US", web)
    assert (song.id, song.title, song.artist, song.album, song.duration_ms) == (
        f"mb:{SONG_MBID}", "Revolution 909", "Daft Punk", "Homework", 315_000)
    assert song.artwork == "https://coverartarchive.org/release/aaaa-bbbb/front-500"

    albums = store.search_albums("daft punk", "US", web)
    assert [(a.id, a.title, a.year) for a in albums] == [(f"mb:{ALBUM_ID}", "Homework", "1997")]  # singles left out


def test_every_catalogue_down_is_a_friendly_error():
    web = Catalogue(apple=False, brainz=False)
    with pytest.raises(store.StoreError, match="HTTP 503"):
        store.search_songs("daft punk", "US", web)
    slow = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(status_code=429, json=lambda: {}))
    with pytest.raises(store.StoreError, match="slow down"):
        store.search_songs("x", "US", session=slow)


def test_country_is_automatic_unless_set(monkeypatch):
    monkeypatch.setattr(store, "default_country", lambda: "JP")
    assert store.country("") == "JP" and store.country("gb") == "GB"
    settings = config.load_settings()
    config.set_setting(settings, "store_country", "auto")
    assert settings.store_country == ""
    with pytest.raises(ValueError):
        config.set_setting(settings, "store_country", "Philippines")


def test_albums_from_either_catalogue():
    web = Catalogue()
    album, songs = store.album_tracks("it:7", "US", web)
    assert (album.title, album.year, songs[0].genre) == ("Discovery", "2001", "Electronic")
    assert [s.title for s in songs] == ["One More Time", "Aerodynamic"]

    album, songs = store.album_tracks(f"mb:{ALBUM_ID}", session=web)
    assert (album.title, album.artist, album.year, album.track_count) == ("Homework", "Daft Punk", "1997", 2)
    assert [(s.track_number, s.disc_number, s.title, s.duration_ms) for s in songs] == [
        (1, 1, "Daftendirekt", 164_000), (2, 1, "WDPK 83.7 FM", 28_000)]
    assert songs[0].album == "Homework" and songs[0].album_artist == "Daft Punk"

    assert store.read_album("itunes:album:7", "US", web).name == "Discovery — Daft Punk"
    assert store.read_album(f"musicbrainz:album:{ALBUM_ID}", session=web).tracks[0].title == "Daftendirekt"
    with pytest.raises(store.StoreError, match="Deezer"):
        store.read_album("deezer:album:302127")  # an album Gotten before Deezer closed its API


def test_artwork_sizes():
    assert store.artwork(ART, 300).endswith("/300x300bb.jpg")
    assert store.artwork(CAA, 100) == "https://coverartarchive.org/release/aaaa-bbbb/front-250"
    assert store.artwork(CAA, 500) == "https://coverartarchive.org/release/aaaa-bbbb/front-500"
    assert store.artwork(CAA, 1000) == "https://coverartarchive.org/release/aaaa-bbbb/front-1200"


def test_getting_songs_and_albums(tmp_path, ipod, monkeypatch):
    web = Catalogue()
    library = Library(config.app_dir() / "library.db")
    album, songs = store.album_tracks("it:7", "US", web)
    collection = store.get_album(library, album, songs)
    assert collection.name == "Discovery — Daft Punk" and collection.spec.ref == "itunes:album:7"
    assert store.get_album(library, album, songs).id == collection.id  # getting it again: same collection
    one_more = store.search_songs("x", "US", web)[0]
    single = store.get_song(library, one_more)
    store.get_song(library, one_more)
    assert single.name == store.SONGS_NAME and len(library.playlist_track_ids(single)) == 1
    assert len(library.tracks_in_playlists()) == 2  # the single is the album's song: stored once

    # Refreshing: the album is read again; "Songs I Got" is left as it is.
    monkeypatch.setattr(store, "_get", lambda url, params, session=None: Catalogue().get(url, params).json())
    assert update.refresh_playlist(library, collection, None).total == 2
    assert update.refresh_playlist(library, library.playlist_by_spec(single.spec), None).total == 1

    # Synced as songs, not as iPod playlists.
    for item in library.tracks_in_playlists():
        path = tmp_path / f"{item.id}.m4a"
        make_audio(path, seconds=1)
        library.update_track(item.id, status="downloaded", file_path=str(path))
    plan = sync.make_plan(library, ipod)
    assert len(plan.copy) == 2 and plan.playlists == []
    sync.apply_plan(library, plan, lambda s: None)
    db = read_db(ipod)
    assert {"One More Time", "Aerodynamic"} <= {s.title for s in itunesdb.songs(db)}
    assert not any(p.name in (collection.name, store.SONGS_NAME) for p in itunesdb.playlists(db, 2))


def test_a_musicbrainz_song_and_album_can_be_gotten(tmp_path):
    library = Library(config.app_dir() / "library.db")
    web = Catalogue(apple=False)
    song = store.search_songs("daft punk", "US", web)[0]
    store.get_song(library, song)
    album, songs = store.album_tracks(f"mb:{ALBUM_ID}", session=web)
    store.get_album(library, album, songs)
    assert store.musicbrainz_song(SONG_MBID, web).title == "Revolution 909"
    assert {i.track.title for i in library.tracks_in_playlists()} == {"Revolution 909", "Daftendirekt", "WDPK 83.7 FM"}


def test_youtube_search_prefers_songs_then_videos():
    def search(term, kind):
        return [{"videoId": "song1", "title": "Official Song", "artists": [{"name": "Daft Punk"}],
                 "duration_seconds": 200, "resultType": "song"}] if kind == "songs" else [
            {"videoId": "clip1", "title": "Daft Punk - Unreleased", "artists": [{"name": "Daft Punk"}],
             "duration_seconds": 200, "resultType": "video"},
            {"videoId": "song1", "title": "Official Song", "artists": [{"name": "Daft Punk"}],
             "duration_seconds": 200, "resultType": "song"}]

    songs = store.search_youtube("daft punk", search)
    assert [(s.id, s.youtube_kind) for s in songs] == [("yt:song1", "song"), ("yt:clip1", "video")]
    assert [s.title for s in songs] == ["Official Song", "Unreleased"]  # "Artist - Song" without the artist
    # The song keeps its own recording (no searching again); the video is downloaded as it is.
    assert store.to_track(songs[0]).youtube_id == "song1"
    assert store.to_track(songs[1]).youtube_id == "clip1"
    assert track_key(store.to_track(songs[1])) == "youtube:clip1"


def test_youtube_song_details_and_key():
    song = store.StoreSong(id="yt:clip1", title="Unreleased", artist="Daft Punk", album="", album_artist="",
                           album_id="", track_number=0, disc_number=0, duration_ms=200_000, release_date="",
                           genre="", artwork="", explicit=False, youtube_kind="video")
    track = store.to_track(song)
    assert (track.title, track.artists, track.youtube_id) == ("Unreleased", ["Daft Punk"], "clip1")


def test_musicbrainz_busy_is_tried_once_more(monkeypatch):
    from synclassic.sources import musicbrainz

    monkeypatch.setattr(musicbrainz, "PAUSE", 0)
    monkeypatch.setattr(musicbrainz, "BUSY_WAIT", 0)
    calls = []

    class Busy:
        def get(self, url, params=None, timeout=None, headers=None):
            calls.append(url)
            if len(calls) == 1:
                return SimpleNamespace(status_code=503, json=lambda: {"error": "busy"})
            return SimpleNamespace(status_code=200, json=lambda: {"releases": [
                {"id": "x", "title": "Discovery", "date": "2001", "artist-credit": [{"name": "Daft Punk"}],
                 "release-group": {"primary-type": "Album"}}]})

    albums = store.musicbrainz_albums("daft punk discovery", session=Busy())
    assert len(calls) == 2 and [a.title for a in albums] == ["Discovery"]
