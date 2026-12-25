"""MusicBrainz: a free, open music catalogue that needs no account.

Synclassic looks songs and albums up here when Apple's catalogue has nothing (a regional release,
an album Apple doesn't carry). Track lists come from MusicBrainz's web service, covers from the
Cover Art Archive. MusicBrainz asks callers to say who they are (User-Agent) and to send at most
one request a second.
"""

from __future__ import annotations

import time

import requests

BASE = "https://musicbrainz.org/ws/2"
COVERS = "https://coverartarchive.org/release"
USER_AGENT = "Synclassic/0.2.8 ( https://github.com/kerthmfy/synclassic )"
PAUSE = 1.0  # MusicBrainz allows one request a second
BUSY_WAIT = 2.0  # when it answers 503 (busy) it usually works a moment later


class MusicBrainzError(RuntimeError):
    pass


def _get(url: str, params: dict, session=None) -> dict:
    http = session or requests
    for attempt in (1, 2):  # 503 "currently busy" now and then: one more try after a short wait
        if PAUSE:
            time.sleep(PAUSE)
        try:
            response = http.get(url, params=params, timeout=20, headers={"User-Agent": USER_AGENT})
        except requests.RequestException as error:
            from synclassic import errors

            raise MusicBrainzError(errors.friendly(error)) from error
        if response.status_code != 503 or attempt == 2:
            break
        time.sleep(BUSY_WAIT)
    if response.status_code in (403, 429, 503):
        raise MusicBrainzError("MusicBrainz asks to slow down; try again in a minute.")
    if response.status_code != 200:
        raise MusicBrainzError(f"MusicBrainz answered HTTP {response.status_code}.")
    try:
        return response.json()
    except ValueError as error:
        raise MusicBrainzError("MusicBrainz sent an unexpected answer.") from error


def artists(item: dict) -> str:
    """The artist credit of a MusicBrainz item, as text ("A, B")."""
    names = []
    for credit in item.get("artist-credit") or []:
        if isinstance(credit, dict):
            name = credit.get("name") or (credit.get("artist") or {}).get("name", "")
            if name and name not in names:
                names.append(name)
    return ", ".join(names)


def search_recordings(term: str, session=None, limit: int = 25) -> list[dict]:
    """Songs (recordings) matching `term`."""
    body = _get(f"{BASE}/recording", {"query": term, "fmt": "json", "limit": limit}, session)
    return body.get("recordings") or []


def recording(mbid: str, session=None) -> dict:
    """One song, with the releases it's on."""
    return _get(f"{BASE}/recording/{mbid}", {"inc": "artist-credits+releases", "fmt": "json"}, session)


def search_releases(term: str, session=None, limit: int = 25) -> list[dict]:
    """Albums (releases) matching `term`."""
    body = _get(f"{BASE}/release", {"query": term, "fmt": "json", "limit": limit}, session)
    return body.get("releases") or []


def release(mbid: str, session=None) -> dict:
    """One album, with its tracks."""
    return _get(f"{BASE}/release/{mbid}", {"inc": "recordings+artist-credits", "fmt": "json"}, session)


def cover_url(mbid: str, size: int = 1200) -> str:
    """The front cover of an album from the Cover Art Archive (250, 500 or 1200 px)."""
    return f"{COVERS}/{mbid}/front-{size}"
