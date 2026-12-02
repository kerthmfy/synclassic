# Synclassic

<p align="center"><img src="docs/banner.png" alt="Synclassic" width="100%"></p>

An all in one music management tool for your iPod!

**Website:** [kerthmfy.github.io/synclassic](https://kerthmfy.github.io/synclassic/)

## How it works

It reads your playlists (Spotify, Deezer, YouTube Music and SoundCloud links, your Spotify account, `.m3u8` files,
CSV exports, folders of your own music, or songs you already have),
finds each song on YouTube Music, downloads it as a tagged **M4A** (or MP3) file with full-size
album art and lyrics, and syncs it all to your iPod. Run it again and it only downloads and
copies what's new.

**Contents:** [What you need](#what-you-need) · [Install](#install) ·
[Your first sync](#your-first-sync) · [Using the app](#using-the-app) ·
[Add playlists](#add-playlists) · [Your iPod](#your-ipod) · [More features](#more-features) ·
[Podcasts](#podcasts) · [Settings](#settings) · [Terminal commands](#terminal-commands) ·
[Something not working?](#something-not-working) · [For developers](#for-developers)

## What you need

- **Mac:**
  - **The download** needs a Mac with Apple silicon (M1 or later) and macOS 14.4 or later.
  - **Installing from source** works on any Mac (Intel too), with [Homebrew](https://brew.sh),
    a free tool that installs the other free tools Synclassic uses.
- **iPod** with Apple's firmware:
  - iPod 5th / 5.5th generation (Video)
  - iPod classic (6th, 6.5th and 7th generation)
  - iPods formatted for Windows (FAT32), which many modded iPods are, work too.
  - Or any iPod running [Rockbox](https://www.rockbox.org).
  - The iPod nano 3G/4G should work but is untested; the nano 5G and later aren't supported.

> **Advisory: what has actually been tested.** Synclassic is used day to day on one iPod: a
> 5.5th generation (Video) with Apple's firmware. The iPod classic (6th, 6.5th, 7th generation),
> the iPod nano 3G/4G and Rockbox are built to the same formats, so it should still work, but
> they haven't been tried on a real iPod as I don't have tons of those of course. If you use one of these iPods, run **Check iPod** first,
> keep the automatic backups (`synclassic ipod restore` puts the last one back), and please
> [report how it went](#something-not-working), good or bad.
- **Optional:** a Spotify login (only needed for Liked Songs and private playlists; pasting a
  playlist's link works without it, see [Log in to Spotify](#log-in-to-spotify-optional)) and a
  Last.fm account for scrobbling.

## Install

1. Download **Synclassic-….dmg** from the
   [latest release](https://github.com/kerthmfy/synclassic/releases/latest).
2. Open it and drag **Synclassic** into **Applications**. 
3. Open **Synclassic**

Everything it needs (ffmpeg and deno) is inside the app, so there's nothing else to install.

> **Advisory: "Synclassic can't be opened" the first time.** Synclassic is free and made by one
> person, and kinda broke so I dont want to deal with having a paid Apple Developer account, so Apple hasn't notarized it and
> macOS blocks it the first time. To open it anyway:
>
> 1. Try to open Synclassic once, and click **Done** (or **OK**) when macOS warns you.
> 2. Open **System Settings → Privacy & Security**, scroll down to the message about Synclassic,
>    and click **Open Anyway**. Enter your password if asked.
> 3. Open Synclassic again and click **Open**.
>
> On macOS 14, right-clicking the app → **Open** also works. You only do this once, and it
> allows Synclassic only: there's no need to turn off Gatekeeper (macOS's app check) for
> everything. If you'd rather not run an app Apple hasn't checked, install from source instead
> (below): you can read every line of it first.

New versions: Help → **Check for Updates…** (and once a day by itself) tells you when there's a
new release; download it and drag it into Applications again to replace the old one.

### Install from source

For Intel Macs, or if you'd like to run the code yourself. It takes a few minutes, and once it's
done you open it like any other app.

**1. Install the tools it needs.** Open Terminal and run:

```bash
brew install python@3.12 ffmpeg deno
```

`ffmpeg` converts and repackages audio (and its `ffplay` plays previews), and `deno` is needed
by the YouTube downloader.

**2. Download Synclassic and set it up:**

```bash
git clone https://github.com/kerthmfy/synclassic.git
cd synclassic
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
```

**3. Check that everything is in place:**

```bash
synclassic doctor
```

It checks that everything Synclassic needs is installed.

**4. Make the app:**

```bash
synclassic install-app
```

This puts a double-clickable **Synclassic.app** in `~/Applications`, with its own icon. Open it
from Finder or Spotlight and drag it to your Dock. The first time, a short setup assistant asks
where your music goes and how the app should look.

The app runs the Synclassic in the `synclassic` folder you downloaded, so keep that folder. If
you move it or recreate `.venv`, run `synclassic install-app` again. Problems are logged to
`~/Library/Logs/Synclassic.log`.

**Using Terminal commands later:** open Terminal, then `cd synclassic` and
`source .venv/bin/activate` before running `synclassic …`. (`synclassic-gui` also opens the app
from there.)

### Updating a source install

```bash
cd synclassic
git pull
source .venv/bin/activate
pip install -e .
```

(Help → **Check for Updates…** tells you when there's a new version; a source install is updated
with the commands above.)

## Your first sync

1. **Add a playlist:** click **＋ Add** and paste a Spotify, Deezer, YouTube Music or SoundCloud
   link, tick playlists from your Spotify account, or import an `.m3u8` / `.csv` file.
2. **Update:** click **⟳ Update**. Synclassic finds each song and downloads it, with its cover
   and lyrics. Songs it couldn't find, or isn't sure about, show under **Needs attention**.
3. **Sync:** plug in your iPod and click **Update & Sync**. If the sync only adds songs and
   playlists it goes straight through; anything that would remove something is shown to you
   first.

Before your first sync, click **Check iPod** on the iPod page (or run `synclassic ipod`). It
changes nothing, and confirms that Synclassic can safely write your iPod's database.

## Using the app

- **＋ Add playlists**: paste a Spotify, Deezer, YouTube Music or SoundCloud link, tick
  playlists from your Spotify account (including Liked Songs), or import an `.m3u8` / `.csv` file.
- **Add Songs from Your Mac** (File menu, ⌘O, or drag files or folders from Finder onto the song
  list): songs you already have, on this Mac or an external drive, into a playlist you pick or a
  new one. They stay where they are (nothing is copied or changed). Songs Synclassic already has
  are marked first, so nothing ends up twice or gets downloaded from YouTube as well.
- **Update & Sync** (top right): asks what to do. **Sync iPod Now** puts what's already
  downloaded on the iPod; **Update & Sync "playlist"** checks just the open playlist and syncs it;
  **Update & Sync Everything** (⇧⌘U) checks every playlist, downloads what's new, then syncs your
  iPod. If the sync only adds songs and playlists it goes straight through;
  removals and playlist take-overs are shown first for you to confirm.
- **⟳ Update**: checks every playlist for changes and downloads what's new. **■ Stop**
  pauses after the current song; updating again continues where it left off.
- **Needs attention**: songs that weren't found or might be the wrong version.
  Double-click a song to see the closest YouTube Music results, **play a preview**, search
  with your own words or paste a link, then **Download this version**.
- **Play music**: double-click a song (in your playlists or on the iPod) and the list plays from
  there. ⏮ ▶ ⏭ and volume are top left; the LCD shows the song with a bar you can drag to seek;
  the cover shows under the source list. Shuffle and repeat are in the bottom bar. Space plays
  and pauses; ⌘→ / ⌘← skip. Songs you listen to past half way (or 4 minutes) are scrobbled to
  Last.fm too.
- Right-click a song or playlist for more (search again, show in Finder, rename, remove).
- **Settings**: music folder, M4A/MP3, YouTube sign-in browser, and the Spotify login.

Everything also works from Terminal with the `synclassic` command (see
[Terminal commands](#terminal-commands)).

## Add playlists

Any of these work. In Terminal you can mix them in one command:

```bash
synclassic add https://open.spotify.com/playlist/XXXXXXXXXXXXXXXXXXXXXX
synclassic add https://www.deezer.com/playlist/XXXXXXXXXX
synclassic add liked
synclassic add "~/Downloads/Road Trip.m3u8" ~/Downloads/export.csv
```

| Input | Login needed? | Notes |
| --- | --- | --- |
| Spotify playlist / album / track link | No | Playlists over 100 songs are read in full by the full-playlist reader (below). |
| Deezer playlist / album / track link | No | Read with Deezer's official public API, any length. The playlist must be public. |
| YouTube Music or YouTube playlist / album / video link | No | Read with yt-dlp. Public or unlisted playlists. |
| SoundCloud playlist (set) / track link | No | Read with yt-dlp. Public sets; songs only offered as 30-second previews are still found on YouTube Music. |
| `liked` (your Liked Songs) | Yes | |
| Your own playlists, any length | Yes | `synclassic add --all-mine` adds Liked Songs plus every playlist you own. |
| `.m3u8` / `.m3u` file | No | Songs that already exist on your Mac are used as-is; others are downloaded. |
| `.csv` export (Exportify, TuneMyMusic) | No | A file with several playlists becomes several playlists. |
| A folder of your own music | No | `synclassic add ~/Music/CDs`: everything in it (subfolders too, FLAC included) as one playlist, in album order. Nothing is downloaded, and new files are picked up at each Update. |

**Your own music.** Your own files (from a folder or a playlist file) are never changed:
Synclassic reads their details and syncs them as they are. Files the iPod can't play, like FLAC,
are converted on their way to the iPod (see [Choose what goes on each iPod](#choose-what-goes-on-each-ipod)).
In the app: **+** → **File or Folder** → **Choose Folder…** for a whole folder as a playlist, or
**Choose File…** / File → **Add Songs from Your Mac** for single songs into a playlist you pick.
If an external drive isn't connected, its songs stay in your playlists and on the iPod until it's back.

For a Deezer, YouTube Music or SoundCloud link, the songs are found on YouTube Music and
downloaded from there, the same way as for a Spotify playlist (Spotify itself only gives the song
list).

### Other music services

Only services that can be read **without scraping their website** are included, so they keep
working when a site changes its look:

| Service | Included? | Why |
| --- | --- | --- |
| Spotify, Deezer | Yes | Official APIs. |
| YouTube Music, SoundCloud | Yes | Read with yt-dlp, which Synclassic already uses for downloads and which is kept up to date. |
| Apple Music | No | Its API needs a paid Apple Developer membership ($99/year) and a secret key that would have to ship inside the app; the only other way is scraping its web pages, which breaks whenever Apple changes them. |
| Tidal | No | Its API needs each user to register a developer app first (like Spotify's login), which is a lot to ask just to read a playlist. |
| Amazon Music, Pandora, others | No | No public API for playlists: scraping only. |

**Any service still works through a CSV file:** export the playlist with a free tool like
[TuneMyMusic](https://www.tunemymusic.com) or [Soundiiz](https://soundiiz.com) (choose "File" /
CSV as the destination), then **+** → **File or Folder** → **Choose File…** in Synclassic.

**Your own changes to playlists and songs.** Right-click songs in a playlist:

- **Add to Playlist** / **Move to Playlist** / **Remove from "…"**: songs you add stay when the
  playlist is updated from Spotify, and songs you take out stay out.
- **Change the order**: drag songs up or down, or **Move to Top** / **Move to Bottom**. Your order
  stays when the playlist is updated (new songs go at the end) and goes on the iPod at the next
  sync. **Back to the Original Order** undoes it. Dragging songs in a synced playlist on the iPod
  page asks whether to keep the order from now on, or only on the iPod until the next sync.
- **New Playlist from Selection…** (or File → **New Playlist**, ⌘N): a playlist of your own,
  which Update leaves exactly as you make it.
- **Get Info…** (⌘I): change the title, artist, album, album artist, genre, year, track or disc
  number of one song or several at once. Your details win over Spotify's at every update, go
  into the song files Synclassic downloaded (your own files aren't changed), and onto the iPod
  at the next sync.

**Save to: this Mac, or straight to the iPod.** When you add a playlist (the Add window), Get a
song or album in Find Music, or right-click a playlist → **Save New Songs To**, choose:

- **This Mac**: as always; the songs go on the iPod at your next sync.
- **This Mac and the iPod**: right after downloading, the new songs are copied to the connected
  iPod by themselves (a sync that only adds; anything that would remove something is asked first).
- **The iPod only**: the same, and once a song is safely on the iPod, Synclassic's copy on this
  Mac is removed to save space ("iPod only" in the list). Songs also in a playlist kept on this
  Mac stay, and your own files (music folders, playlist files) are never removed. If another iPod
  should have the song, it's downloaded again for that one.

The default for new playlists is in Settings (New songs go to). Terminal: `synclassic add <link>
--to ipod` (or `both`, `mac`); `synclassic update` then copies the new songs to the connected iPod.
The background update never writes to the iPod.

### Find Music (songs and albums)

Not everything is in a playlist: click **Find Music** (under LIBRARY), search for a song, album
or artist, and **Get** a song or **Get Album**. Results come from Deezer's catalogue (one for the
whole world) and Apple's (for your own country, so local releases show up too), merged without
duplicates, with accurate song info and 1000 px covers. The audio is found on YouTube Music and
downloaded like playlist songs. Gotten albums each appear as a collection; single songs go to
**Songs I Got**. On the iPod they show under Albums, Artists and Songs (they aren't made into
iPod playlists). Apple's country is your Mac's region unless you set one in Settings
(`synclassic config store_country PH`). Terminal: `synclassic find albums daft punk discovery`,
then `synclassic get album <id>`.

### Long playlists without logging in

Spotify only shares the first 100 songs of a playlist with apps that aren't logged in. For
longer public playlists, Synclassic opens Spotify's own web page in a small window, scrolls
through the song list automatically and reads every row (about 15 seconds for 150 songs).
You can watch it work and cancel at any time. It reads the page only; nothing is kept.

It's on by default: turn it off in Settings or with `synclassic config full_playlist_reader off`.
If Spotify changes its page and the reader can't finish, Synclassic keeps the first 100 songs and
tells you so.

### Log in to Spotify (optional)

Logging in is needed for Liked Songs and for playlists longer than 100 songs.

1. Open the [Spotify developer dashboard](https://developer.spotify.com/dashboard) and click **Create app**.
2. Add this exact Redirect URI: `http://127.0.0.1:8898/callback`, and tick **Web API**.
3. Copy the app's **Client ID**, then run `synclassic login` and paste it.

Spotify rules since February 2026: the developer account needs **Premium**, and personal apps
can only read the songs of playlists you **own or collaborate on**. For playlists you only
follow, Synclassic falls back to the public reader (first 100 songs). Tip: in Spotify, add
those songs to a playlist of your own.

### Pick the right version yourself

When Synclassic isn't sure it found the right recording (or found nothing), the song shows under
**Needs attention** in the app: double-click it to pick. In Terminal:

```bash
synclassic review
```

For each of those songs you get the closest YouTube Music results, with the length difference
and a match score. You can:

- `p 2`: listen to choice 2 first (press Enter to stop)
- `2`: download choice 2
- `s some other words`: search with your own words
- `u <link>`: paste a YouTube / YouTube Music link you found
- `k`: keep the current file, `n`: skip, `q`: quit

To redo any single song: `synclassic show "Playlist name"` shows each song's number, then
run `synclassic pick <number>`.

**Not on YouTube?** In Needs Attention, right-click a song → **Use My Own File…** to use an
audio file from your Mac instead (it's copied into your music folder with the song's info and
cover). **Search All Again** retries every song that wasn't found or failed.

### Where files go

Pick a layout in Settings (or `synclassic config folder_layout playlist`):

**Artist / Album / Song** (default)

```
~/Music/Synclassic/
  Music/<Album artist>/<Album>/<Track>.m4a
  Playlists/<Playlist name>.m3u8
```

**One folder per playlist**

```
~/Music/Synclassic/
  <Playlist name>/<Artist> - <Title>.m4a
  <Playlist name>/<Playlist name>.m3u8      in the same order as Spotify
  Playlists/<Playlist name>.m3u8
```

A song that's in several playlists appears in each playlist's folder but is stored once (a
"hard link": one file, listed in several folders), so it doesn't use extra space. Switching
layouts moves your existing files; renaming or removing a playlist updates its folder.

Change the main folder with `synclassic config music_dir /path/to/folder`.

## Your iPod

> Tested on a real iPod 5.5th generation (Video) only; see the
> [advisory](#what-you-need) for the other models and Rockbox.

Synclassic manages the iPod 5th/5.5th generation (Video) and the **iPod classic** (6th, 6.5th
and 7th generation) with Apple's firmware. The iPod classic only accepts a database signed with
its own FireWire ID (a 16-digit hardware number); Synclassic finds it on the iPod or in your
Mac's USB information, checks it against the iPod's current signature, and signs every change.
If it can't find it, `synclassic ipod` says how to add it. (The iPod nano 3G/4G uses the same
signature and should work too, but is untested; the nano 5G and later aren't supported.) iPods
formatted for Windows (FAT32), which many modded iPods are, work the same way: Synclassic
ignores the "._" files macOS leaves on them and skips files of 4 GB or more, which FAT32 can't hold.

### Check, preview, sync

In the app, the iPod page has **Check iPod**, **Update & Sync** and **Sync Only** (also in the
iPod menu as **Sync iPod**). These sync every playlist chosen for the iPod.

**Just one playlist:** select a playlist and click **Update & Sync** next to Update Playlist (or
right-click it → **Update & Sync This Playlist**). It updates that playlist, then syncs only it:
its new songs are copied and its iPod playlist updated, and every other playlist on the iPod stays
exactly as it is. A song taken out of it leaves the iPod only if Synclassic added it and no other
playlist has it. Terminal: `synclassic update "Road Trip"`, then `synclassic ipod sync --only "Road Trip"`.

In Terminal:

**1. Check it** (read-only, nothing is changed):

```bash
synclassic ipod
```

It shows the model, songs and playlists, checks that Synclassic can rebuild your iPod's
database **byte-for-byte**, and runs a write test on a copy in memory. Syncing only works
when this passes.

**2. Preview a sync** (nothing is changed):

```bash
synclassic ipod sync --dry-run
```

**3. Sync**, then eject:

```bash
synclassic ipod sync
synclassic ipod eject
```

### What a sync does

- Copies the songs of your Synclassic playlists to the iPod. Songs that are **already on the
  iPod** (same artist, title and length) are reused, not copied again, and keep their play counts.
- Creates each playlist on the iPod in Spotify order. Songs already on the iPod are used even
  if Synclassic hasn't downloaded them.
- An iPod playlist with **the same name** is taken over (filled with Synclassic's songs), but
  only once every one of its songs is ready (on the iPod or downloaded). Until then the iPod's
  version is left exactly as it is, so a playlist never loses songs. Rename a playlist in
  Synclassic to match an existing iPod playlist if you want that one taken over.
- Saves plays, skips and ratings from the iPod first.
- Before anything changes, the sync shows a preview: each playlist with what happens to it
  (no changes, new, updated, replaces the iPod's own playlist, or waiting) and how many of its
  songs aren't ready. A playlist that's waiting can be replaced right there (Replace anyway), and
  **Show the Songs Not Found** takes you to the songs that need a match picked.
- Removes songs **Synclassic added** once no playlist uses them. Music you put on the iPod
  some other way is never deleted, and your other playlists are left as they are.

While syncing, the iPod in the source list turns into spinning sync arrows and the iPod drawing
says "Do not disconnect." with the progress, as in iTunes 7; a chime plays when it's done (Settings).

**Safety:** the iPod's database is backed up before every sync (the last 10 are kept). To go back:

```bash
synclassic ipod restore
```

### Choose what goes on each iPod

On the iPod page, **Choose Playlists…** sets which playlists go on that iPod (all of them, or the
ones you tick) and how big its songs are: as they are, or converted to 256, 192 or 128 kbps AAC so
more fits (128 kbps holds about twice as many). It shows how much the chosen playlists need
against what the iPod holds. Each iPod keeps its own choice (saved on the iPod), so a small iPod
can carry just your favourites. If a sync doesn't fit, Synclassic says which size would make it
fit. Terminal:

```bash
synclassic ipod playlists                 # list them, [x] = on this iPod
synclassic ipod playlists 1 4 "Road Trip"  # only these (numbers or names); 'all' for every one
synclassic ipod size 128                   # or 256, 192, as-is
```

Your files on the Mac are never changed: converted copies are made while syncing, then deleted.
Songs already on the iPod stay as they are. **FLAC** and other files the iPod can't play are
converted the same way, to Apple Lossless (same sound) or, with `synclassic config lossless_to aac`,
256 kbps AAC. With **several iPods** connected, pick one at the top of the iPod page (or
`--ipod NAME` in Terminal); an iPod you plug in is shown straight away.

### Rockbox

> Not yet tried on a real iPod running Rockbox (see the [advisory](#what-you-need)).

On an iPod running [Rockbox](https://www.rockbox.org) (the open-source firmware), Synclassic
copies songs as plain files to `Music/Artist/Album/` with a `cover.jpg`, and writes each playlist
as `Playlists/Name.m3u8`. Only what Synclassic added is ever removed; your own files there are
left alone. Afterwards, update Rockbox's database on the iPod (Settings → General → Database →
Update Now, or turn on Auto Update). An iPod with both Rockbox and Apple's firmware is synced for
Apple's unless you tick **Sync for Rockbox** in the app (or run `synclassic ipod mode rockbox`).

### Managing the iPod in the app

Plug it in and it appears under DEVICES with Music, Albums, Artists, Genres and all its
playlists. Right-click or drag, like iTunes:

- **New Playlist** (empty, or from selected songs), **Rename**, **Delete**, **Export as .m3u8**,
  **Import .m3u8** (songs already on the iPod are used; files on your Mac are copied over).
- **Drag songs** onto an iPod playlist to add them; drag within a playlist to reorder (or
  right-click → Move to Top/Bottom). **Delete** removes from the playlist.
- **Delete from iPod** removes songs and their files.
- Smart playlists and playlists Synclassic keeps in sync from Spotify aren't edited here (the
  next sync would overwrite the changes); change those in Spotify.

Each change is checked, written safely and verified, like a sync; the iPod is backed up before
the first change of each session.

**Songs already on your iPod** show a small iPod in the song list. With Settings → "Don't
download songs that are already on my iPod", they aren't downloaded at all (they show "On iPod")
and still go into the iPod's playlists from the iPod's own copy.

<details>
<summary><b>Maintenance</b>: Get Info, Backups, Clean Up, Last.fm, On-The-Go → Spotify, Fix Squeaky Songs (iPod menu, or the buttons on the iPod page)</summary>

- **Get Info** (⌘I, or right-click a song): edit name, artist, album artist, album, genre, year,
  track and disc number, for one song or many at once (only fields you change are applied).
- **Backups…**: every backup with its date and song count; **Restore** puts one back (the current
  library is backed up first, so a restore can be undone).
- **Clean Up…**: song files on the iPod that its library doesn't list (add them back, or delete
  them), songs whose file is missing (remove them), and songs that are on the iPod more than
  once (the best copy stays; playlists that had another copy get the kept one).
- **Scrobble Now**: sends the plays your iPod logged to Last.fm (Settings → Last.fm → **Connect
  to Last.fm**, then approve in the browser; your password never goes through Synclassic).
  Synclassic's own Last.fm API key lives in `src/synclassic/lastfm_app.py`; anyone can use their
  own instead under Settings → Last.fm → Advanced. Plays are saved at every sync or change, so none are lost offline;
  with "Scrobble automatically after each sync" they're sent right after syncing. Each play
  counts; plays older than 2 weeks and songs under 30 seconds are rejected by Last.fm.
  Terminal: `synclassic lastfm login`, `synclassic lastfm scrobble`.
- **5 stars = loved**: a song you rate 5 stars on the iPod (hold the centre button while it
  plays) is loved on Last.fm at the next sync; lowering a 5-star rating un-loves it. They wait
  with the plays when you're offline. Turn off in Settings → Last.fm.
- **On-The-Go → Spotify**: On-The-Go playlists you make on the iPod become iPod playlists at the
  next sync and, when you're logged in to Spotify, private playlists in your Spotify account with
  the same songs. Songs Synclassic got from Spotify are added exactly; others are looked up by
  artist, title and length. If you logged in to Spotify before this existed, log in once more so
  Synclassic may make playlists. Turn off in Settings → Spotify.
- **Fix Squeaky Songs…**: if songs on your iPod squeak now and then (see the story under **Audio
  quality** in Settings below), this re-encodes the AAC songs that weren't made by Apple's encoder
  (YouTube's, and most download tools') on the iPod in place with Apple's encoder at 256 kbps: each stays the same song (play counts, ratings,
  playlists and covers stay), the iPod is backed up first, and you can stop and run it again any
  time. iTunes' own AAC, Apple Lossless and MP3 are left alone. A song whose file is damaged
  (its audio doesn't decode cleanly) gets a fresh copy from YouTube Music instead, if there's a
  confident match, put into the same iPod song so its play counts and playlists stay. Terminal:
  `synclassic ipod fix-squeaks` (`--dry-run` lists them; song titles after it fix only those).
- **Technical Details** on the iPod page: serial number, database, artwork, leftovers, missing
  files, plays not yet saved, last sync, backups.

</details>

<details>
<summary><b>iPod extras</b>: audiobooks, contacts &amp; calendars, smart playlists, album art</summary>

**Add Audiobooks…** (iPod menu, or `synclassic ipod audiobooks FILE.m4b`): audiobooks go to the
iPod's Music → Audiobooks menu, remember where you stopped, are left out of shuffle, and keep the
chapters of `.m4b` files.

**Contacts, Calendars & Notes…** (iPod menu): for the iPod's Extras menu. Copy your Mac's
contacts (from the Contacts app) or `.vcf` files, calendars exported from Calendar (`.ics`), and
your Apple Notes or `.txt` files. Copying again replaces what Synclassic copied before; anything
else on the iPod stays. (macOS asks once for permission to read Contacts and Notes.)

**Smart Playlists…** (iPod menu, or `synclassic ipod smart`): Recently Added, Recently Played,
Top 25 Most Played, My Top Rated and Never Played, as real iPod smart playlists. The iPod keeps
them up to date as you play, and every sync refreshes them.

**Fix Album Art…** (iPod menu, File menu, or `synclassic ipod art`): finds albums whose cover
is missing or small enough to look pixelated (under 300 px), on the iPod and among the songs
on your Mac, and looks for sharp ones: the album's Spotify cover for songs Synclassic
downloaded, then Deezer, then Apple Music. You see the old and new cover side by side and pick
which to put on. Synclassic's own copies on your Mac get the new cover too, so later syncs keep
it. "Also check covers that can't be measured" includes songs whose cover isn't inside the
file (often ones from iTunes); for those only a 600 px or larger cover is offered. Terminal:
`synclassic ipod art` lists what it would change; add `--apply` to do it (`--all` = every album).

**Album art:** songs Synclassic copies get their cover (the one embedded in the downloaded
file) in the sizes your iPod uses (100×100 and 200×200 on the 5G/5.5G). Songs added before
album art was supported get it on the next sync. Covers shared by several songs are stored
once. Existing artwork is never changed: the image files are only ever added to, and the
artwork database is backed up with the music database.

</details>

## More features

<details>
<summary><b>Listening</b>: Mini Player, lyrics (karaoke), visualizer, appearances, Cover Flow, Virtual iPod</summary>

**Mini Player and menu bar**: Controls → **Mini Player** (⇧⌘M) is a small always-on-top window
with the controls and display; a music note in the menu bar shows the current song with Play,
Next and Previous (turn off in Settings). With Last.fm connected, songs you play in Synclassic
show as "Now Playing" on your profile and are scrobbled right away (Settings → Last.fm).

**Lyrics (karaoke)**: View → **Lyrics** (⇧⌘L, or the speech bubble at the bottom) shows the
playing song's lyrics with the line being sung large and bright, scrolling along with the song;
click a line to jump there. Timed lyrics come from LRCLIB (and are kept for next time); songs
without timed lyrics show their plain lyrics.

**Visualizer**: View → **Visualizer** (⌘T) shows bars that move with the playing song.

**Appearance**: Settings → **Appearance**: Aqua (the original), Graphite (Apple's grey version),
Midnight (dark), or Automatic (Midnight when macOS is in Dark Mode). It changes right away.

**Cover Flow**: the iPod's Albums page shows its covers as a grid or in Cover Flow (click,
drag, scroll or use the arrow keys; the album's songs show underneath).

**Virtual iPod**: the iPod on the iPod page works like the real one, with its menus built from
your iPod's library (Music → Playlists / Artists / Albums / Songs / Genres, Podcasts, Shuffle
Songs, Now Playing). Circle the click wheel with the mouse (or scroll, or use the arrow keys),
click the center button (Return) to choose and MENU (Esc) to go back; the wheel's ⏯ ⏮ ⏭
control playback, and songs play through the app.

</details>

<details>
<summary><b>Listening Stats and iPod Rewind</b></summary>

**Listening Stats** (under LIBRARY): your top songs, artists, albums and genres for the last 7 or
30 days (from plays Synclassic records from now on: the iPod's at each sync and songs played in
the app), or all time from the iPod's own play counts.

**iPod Rewind** (Listening Stats → iPod Rewind…): your year, last 30 days or iPod all-time as
a picture to share (1080×1350): top songs on an iPod screen, top artists, top album, plays and hours.

</details>

<details>
<summary><b>Song details</b>: Sound Check, lyrics, genres &amp; years, music videos</summary>

**Sound Check**: Synclassic measures how loud each song is (once, right after downloading) and
gives the iPod its Sound Check value at sync, so quiet and loud uploads play at a similar
volume. Turn it on on the iPod: Settings → Sound Check. Songs Synclassic didn't add get it with
iPod → **Sound Check for Other Songs…** (or `synclassic ipod soundcheck`). Turn measuring off in
Settings (or `synclassic config sound_check off`).

**Lyrics**: each downloaded song gets its lyrics (from lrclib.net, a free lyrics database)
inside the file, and the iPod shows them: play a song and press the center button. **Get
Lyrics…** (File or iPod menu, or `synclassic lyrics`) fills in songs you already have, on this
Mac and on the iPod, including songs Synclassic didn't add. Songs lrclib.net doesn't know are
asked about again after a month. Turn off in Settings (or `synclassic config lyrics off`).

**Genres & years**: Spotify doesn't give songs a genre, so Synclassic fills in each download's
genre and year from Deezer's catalogue (Apple Music's as a fallback); the iPod's Genres menu
then works. **Fill In Genres & Years…** (File or iPod menu, or `synclassic info`) does the same
for songs you already have, on this Mac and on the iPod; nothing already filled in changes.

**Music videos** (Settings, off by default): Update also gets each song's official music video
from YouTube and converts it to what the 5G/5.5G plays (H.264, 640×480, AAC); sync puts them in
the iPod's Videos → Music Videos. About 30–50 MB and a minute or two of converting per video.
Songs without an official video are looked for again after a month.

</details>

<details>
<summary><b>Automatic updates</b>: sync when the iPod is plugged in, check for new songs in the background</summary>

Settings → "Update & Sync by itself when the iPod is plugged in" (anything that would remove
songs or playlists is still shown first), and "Check for new songs in the background" (every
3/6/12/24 hours, even with the app closed: a macOS LaunchAgent runs `synclassic update`; log in
`~/Library/Logs/Synclassic-background.log`). Terminal: `synclassic background on --every 6`,
`synclassic background off`. Only one update runs at a time.

</details>

## Podcasts

Click **Podcasts** (under LIBRARY) and press **Subscribe…**: search Apple's podcast directory
by name, or paste a show's feed (RSS) address. Each show lists its episodes under a disclosure
triangle, newest first; a blue dot marks an episode you haven't played.

- **Update Podcasts** (also part of **Update All** and **Update & Sync**) checks every show for
  new episodes and downloads the newest unplayed ones it keeps (3 by default; right-click a
  show → **Keep on iPod** to change it, or "None" to keep a show off the iPod).
- Double-click an episode to play it (one not downloaded yet is downloaded). An episode played
  to the end is marked played; right-click for **Mark as Played / New**, **Download**,
  **Remove Download**, **Unsubscribe…**.
- **On the iPod**, episodes appear in its own **Podcasts** menu, grouped by show, with the blue
  dot, a remembered position, and left out of shuffle, like iTunes did it. Episodes you finish on
  the iPod are marked played at the next sync and make way for newer ones; played episodes
  Synclassic put there are removed. Podcasts already on the iPod (from iTunes) are recognised
  and never deleted. The show's artwork goes on with each episode.
- Podcast plays aren't scrobbled to Last.fm.
- Files go to `Podcasts/<Show>/` in your music folder.

Terminal: `synclassic podcast search <name>`, `synclassic podcast add <feed address>`,
`synclassic podcast update`, `synclassic podcast` (list), `synclassic podcast keep <n> <episodes>`,
`synclassic podcast remove <n>`.

## Settings

Everything is in the app's **Settings** window. In Terminal:

```bash
synclassic config
```

| Setting | Default | |
| --- | --- | --- |
| `format` | `m4a` | `m4a` (AAC) or `mp3` |
| `mp3_quality` | `v0` | `v0` or `320` (when `format` is `mp3`) |
| `music_dir` | `~/Music/Synclassic` | |
| `cookies_from_browser` | off | e.g. `safari`: YouTube Music Premium members get 256 kbps AAC |
| `download_pause` | `2` | seconds between downloads |
| `parallel_downloads` | `2` | songs downloading at once (1–3; more is faster, but YouTube may slow down quick downloads) |
| `lossless_to` | `alac` | what FLAC becomes on the iPod: `alac` (Apple Lossless) or `aac` (256 kbps) |
| `lastfm_love` | `on` | love songs on Last.fm that you rate 5 stars on the iPod |
| `download_to` | `mac` | where new songs go: `mac`, `both` (this Mac and the iPod right away) or `ipod` (only the iPod) |
| `otg_to_spotify` | `on` | make the iPod's On-The-Go playlists in your Spotify account too |
| `full_playlist_reader` | `on` | read public playlists over 100 songs from Spotify's web page |
| `folder_layout` | `artist` | `artist` (Artist/Album/Song) or `playlist` (one folder per playlist) |
| `apple_aac` | `on` | re-encode downloaded AAC with Apple's encoder on its way to the iPod (YouTube's AAC squeaks on Apple's iPod firmware) |

**Album art:** Spotify's 640 × 640 cover is used whenever the song came from Spotify (Spotify
pages often show a 64 px thumbnail; Synclassic always asks for the full-size one), otherwise
YouTube Music's album art at up to 1000 px. Covers under 300 px are only used when nothing
sharper exists.

**Audio quality:** YouTube Music serves AAC in M4A, and in `m4a` mode the files on your Mac keep
that audio exactly as downloaded. On its way to an iPod with Apple's firmware, each of these
songs is re-encoded once to 256 kbps AAC with Apple's own encoder (the one iTunes used). Your own
music and iTunes files go to the iPod as they are, and Rockbox gets the files unchanged.

*Why this is here:* on the iPod Synclassic was made with (a 5.5G with Apple's firmware), songs
downloaded from YouTube played with short, loud squeaks now and then, while the same songs played
clean on the Mac. A listening test settled it: copies with new tags or a new container still
squeaked, and only a copy re-encoded with Apple's own encoder played clean, every time. It isn't
known whether every iPod model or firmware does this, but at 256 kbps the re-encoded copy is very
hard to tell apart from the original, so it's on for everyone. Turn it off in Settings ("No
squeaks") or with `synclassic config apple_aac off`. For songs already on the iPod (from
Synclassic or any other tool), see **Fix Squeaky Songs…** below.

## Terminal commands

Everything in the app also works from Terminal (after `cd synclassic` and
`source .venv/bin/activate`). The ones you'll use most:

```bash
synclassic update                # check every playlist and download what's new
synclassic list                  # how each playlist is doing
synclassic review                # pick the right version of uncertain songs
synclassic ipod                  # check the iPod (read-only)
synclassic ipod sync --dry-run   # preview a sync
synclassic ipod sync             # sync
synclassic ipod sync --only NAME # sync just that playlist
```

`synclassic update` checks every playlist for added, removed and re-ordered songs, downloads only
what's new, and rewrites the playlists.

Also: `rename`, `remove` (files are kept), `clean` (delete songs no playlist uses), `logout`,
`spotify-playlists`, `genius` (make a playlist from a song). Run `synclassic --help` for
everything.

## Something not working?

Help → **Report a Problem…** gathers what someone would need to help: versions, settings, the
iPod's model and check result, the last error and the end of the activity log, with passwords,
keys, tokens, e-mail addresses and your user name taken out. You read it first, then copy it,
save it, or open a GitHub issue with it; nothing is sent by itself. Terminal:
`synclassic report --out ~/Desktop/synclassic-report.txt`.

The app's log is `~/Library/Logs/Synclassic.log`, and `synclassic doctor` checks the tools it
needs.

## Notes

- Settings, login and the library database live in `~/Library/Application Support/Synclassic`.

## Legal

- **For personal use.** Synclassic is meant for putting music you have the right to listen to on
  your own iPod. You're responsible for following copyright law where you live and the terms of
  the services you use. Downloading from YouTube is against YouTube's Terms of Service.
- **What it does and doesn't do.** Playlists are read from Spotify, Deezer and the others only for
  their song lists (names, artists, lengths, covers); no audio comes from Spotify or Deezer, and
  Synclassic doesn't remove or get around DRM. Songs are fetched with
  [yt-dlp](https://github.com/yt-dlp/yt-dlp), a separate open-source project.
- **No music in this project.** The repository, the app and the website contain no music. Tests
  use generated tones and an anonymized test database, and screenshots use demo data.
- **Not affiliated** with Apple, Spotify, Google / YouTube, Deezer or SoundCloud. iPod, iTunes,
  Spotify, YouTube, Deezer and SoundCloud are trademarks of their owners, named here only to say
  what Synclassic works with.
- **No warranty.** Synclassic is free software under the GPL-3.0-or-later license and comes
  without any warranty (see [LICENSE](LICENSE)). It backs up your iPod before changing it, but
  keep your own backups of music that matters to you.

## For developers

### The standalone app (.dmg)

`Synclassic.app` with Python, ffmpeg and deno inside: no Homebrew, no Terminal. The first time
it opens, a short setup assistant asks where your music goes and how the app should look. Two
ways to make it:

- **On GitHub**: push a version tag (`git tag v0.2.0 && git push --tags`) or run Actions → **Mac
  app** → Run workflow. GitHub builds it on a Mac; the `.dmg` is attached to the release (or to
  the workflow run).
- **On your Mac**: `packaging/build_mac_app.sh` → `dist/Synclassic.app` and `dist/Synclassic-<version>.dmg`.
  With Xcode installed, the glass icon (Icon Composer) is compiled in.

ffmpeg 6.0 and deno 2.4.5 are downloaded during the build at exact versions, and each download's
fingerprint is checked (`packaging/fetch_tools.sh`; their licences go inside the app). If they
can't be fetched, the app is built without them and uses Homebrew's.

**New versions**: Help → **Check for Updates…** (and once a day by itself, Settings → General)
looks at this repository's latest release and offers its `.dmg`. Nothing installs by itself.

**Signing**: without an Apple Developer account the app is signed ad hoc, so macOS blocks it the
first time it's opened: open System Settings → **Privacy & Security** and click **Open Anyway**
(on macOS 14 and earlier, right-click the app → **Open** also works). With a Developer ID ($99/year), add these repository secrets and
GitHub signs and notarizes it, so it opens like any app: `MACOS_CERTIFICATE` (your Developer ID
Application certificate as a base64 `.p12`), `MACOS_CERTIFICATE_PASSWORD`, `MACOS_SIGN_ID`
(e.g. `Developer ID Application: Your Name (TEAMID)`), `APPLE_ID`, `APPLE_TEAM_ID` and
`APPLE_APP_PASSWORD` (an app-specific password). On your own Mac, the same with
`SYNCLASSIC_SIGN_ID=… packaging/build_mac_app.sh` (see the top of the script).

### Development

```bash
pip install -e '.[dev]'
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

The tests never touch the network or a real iPod. Some need `ffmpeg`.

The banner at the top of this page is `docs/banner/banner.html` (text, colours and layout are
easy to change there; open it in a browser to preview). Turn it into `docs/banner.png` with the
command below; it uses Chrome, Chromium, Brave or Edge if you have one (invisibly), otherwise Qt:

```bash
python docs/banner/render.py
```

## AI disclosure

roughly 70-80% of this project were AI assisted with my own supervision and carefully reviewing each of its output. If you're against AI-made tweaks/apps then this is not for you. These were just personal projects of mine that i'd love to share with y'all :)

## License

Licensed under GPL-3.0-or-later. The banner's font is Inter (SIL Open Font License, see
`docs/banner/fonts/LICENSE.txt`).
