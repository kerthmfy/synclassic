# Synclassic

<p align="center"><img src="docs/banner.png" alt="Synclassic" width="100%"></p>

An all in one music management tool for your iPod!

**Website:** [kerthmfy.github.io/synclassic](https://kerthmfy.github.io/synclassic/)

Paste a playlist link, plug in your iPod, and the songs end up on it. Covers, lyrics and all.
No iTunes needed.

It works with Spotify, YouTube Music and SoundCloud playlists, and with music files you already
have. The first time it opens, a short walkthrough shows the cable you need, watches your iPod
appear, and starts you off with a search or a playlist link.

## What you need

- A Mac with Apple silicon (M1 or later) and macOS 14.4 or later.
  On an Intel Mac, [install from source](#install-from-source) instead.
- An iPod 5th / 5.5th generation (Video) or an iPod classic. Rockbox works too.
- Its cable (30-pin to USB-A), and on newer MacBooks a USB-C adapter that carries data — some
  adapters only charge, and the iPod won't appear through those.

> Synclassic is used day to day on one iPod, a 5.5G. The iPod classic, nano 3G/4G and Rockbox
> should still work, but they haven't been tried on a real iPod as I don't have tons of those of
> course. If you have one, click **Check iPod** first and please
> [report how it went](#something-not-working), good or bad.

## Install

1. Download the `.dmg` from the [latest release](https://github.com/kerthmfy/synclassic/releases/latest).
2. Drag **Synclassic** into **Applications**.
3. Open it.

> **"Synclassic can't be opened"?** Synclassic is free and made by one person, and kinda broke so
> I dont want to deal with having a paid Apple Developer account, so Apple hasn't notarized it and
> macOS blocks it the first time. To open it anyway:
>
> 1. Open it once and click **Done**.
> 2. Go to **System Settings → Privacy & Security** and click **Open Anyway**.
>
> You only do this once.

Help → **Check for Updates…** tells you when a new version is out.

### Install from source

For Intel Macs, or if you'd rather run the code yourself. You need [Homebrew](https://brew.sh).

```bash
brew install python@3.12 ffmpeg deno
git clone https://github.com/kerthmfy/synclassic.git
cd synclassic
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
synclassic install-app
```

That puts **Synclassic** in `~/Applications`. Keep the `synclassic` folder, the app runs from it.
To update later: `git pull` and `pip install -e .` in that folder.

## Your first sync

1. Open Synclassic: the short walkthrough shows what you need and watches as you plug your iPod in.
2. Find a song in **Find Music**, or paste a playlist link with **＋ Add**.
3. Click **⟳ Update**. Synclassic finds every song and downloads it.
4. With the iPod plugged in, click **Update & Sync** and pick **Sync iPod Now**.

The first time, click **Check iPod** on the iPod page. It doesn't change anything, it just makes
sure Synclassic can read your iPod safely.

## Good to know

- Synclassic never removes anything from your iPod without showing you first, and it backs up
  the iPod's database before changing it.
- New here or showing someone? **Help → Show Welcome Walkthrough…** brings back the three-page
  guide: the cable and adapter, plugging in your iPod, and where your music comes from.
- Already have some songs? **File → Add Songs from Your Mac** (or **Add Your Music…** in Find
  Music). They stay where they are, and nothing gets downloaded twice.
- Not in any playlist? **Find Music** searches Apple's catalogue and MusicBrainz, with a **YouTube**
  tab for songs even the stores don't have — unreleased ones and videos included.
- Private YouTube playlists and Liked Music work when the browser you're signed in to YouTube
  with is chosen under **Settings → YouTube sign-in from**.
- Everything needs filling in? **Tidy My iPod** (iPod or File menu) checks the iPod and adds missing
  lyrics, genres, years and album art in one go. Failed downloads also retry by themselves.
- A song missing or the wrong version? It shows up under **Needs Attention**. Double-click it
  and pick the right one.
- Drag songs up and down to change the order. Your order stays.
- The Spotify login is optional. You only need it for Liked Songs and private playlists.
- Apple Music or Tidal? Export the playlist as a CSV file with
  [TuneMyMusic](https://www.tunemymusic.com) or [Exportify *for spotify](https://exportify.net/) and add that file.
- Everything works from Terminal too: `synclassic --help`.

Podcasts, Last.fm, Rockbox, settings and everything else are in the **[full guide](GUIDE.md)**.

## Something not working?

Help → **Report a Problem…** puts together what's needed to help (passwords and keys are taken
out). You read it first, then you can open a
[GitHub issue](https://github.com/kerthmfy/synclassic/issues) with it.

## Legal

Synclassic is for personal use, with music you have the right to listen to. You're responsible
for following copyright law where you live and the terms of the services you use. Downloading
from YouTube is against YouTube's Terms of Service.

Spotify, YouTube Music and the others are only read for their song lists. No audio comes from
Spotify, and Synclassic doesn't get around DRM. Songs are fetched with
[yt-dlp](https://github.com/yt-dlp/yt-dlp), a separate open-source project. There's no music in
this project: the tests use generated tones and the screenshots use demo data.

Synclassic isn't affiliated with Apple, Spotify, Google / YouTube, MusicBrainz or SoundCloud. Their
names are trademarks of their owners and are only used to say what Synclassic works with.

Under the GPL-3.0 (see
[LICENSE](LICENSE)).

## AI disclosure

Roughly 70-80% of this project were AI assisted with my own supervision and carefully reviewing each of its output. If you're against AI-made tweaks/apps then this is not for you. These were just personal projects of mine that i'd love to share with y'all :)


## License

Licensed under GPL-3.0
