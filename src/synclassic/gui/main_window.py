"""The main Synclassic window, in the style of iTunes 7 on Mac OS X (see gui/theme.py)."""

from __future__ import annotations

import pathlib
import sqlite3
import subprocess
import sys

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFont, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from synclassic import __version__, playlist_writer
from synclassic.config import app_dir, load_settings
from synclassic.gui import theme
from synclassic.gui.add_dialog import AddDialog
from synclassic.gui.full_reader_bridge import FullReaderBridge
from synclassic.gui.picker_dialog import fmt_time, open_picker
from synclassic.gui.settings_dialog import SettingsDialog
from synclassic.gui.ipod_views import AlbumsPage, BrowserPage, SongTable
from synclassic.gui.player import Player, PlayItem
from synclassic.gui.podcasts_view import PodcastsPage
from synclassic.gui.widgets import (
    COUNT_ROLE,
    DEPTH_ROLE,
    ICON_ROLE,
    SECTION_ROLE,
    CapacityBar,
    FlowRow,
    GlossyButton,
    GradientBar,
    LibrarySongList,
    IPodGraphic,
    LcdDisplay,
    SourceList,
    SourceListDelegate,
    STARS_ROLE,
    StarRatingDelegate,
    StatusPillDelegate,
    speaker_pixmap,
)
from synclassic.gui.workers import Task, run_in_background
from synclassic.library import Library, LibraryPlaylist, LibraryTrack
from synclassic.sources import spotify_auth
from synclassic.sources.spotify_api import SpotifyClient
from synclassic.update import add_inputs, download_missing, finalize, refresh_playlist

ATTENTION = "__attention__"
IPOD = "__ipod__"
PODCASTS = "__podcasts__"
STATS = "__stats__"
FIND = "__find__"
SPECIAL = (None, ATTENTION, IPOD, PODCASTS, STATS, FIND)  # sources that aren't Synclassic playlists
ATTENTION_STATUSES = ("review", "unmatched", "failed")

STATUS = {
    "downloaded": "Ready",
    "local": "Mac file",
    "ipod": "iPod only",
    "review": "Check",
    "pending": "Waiting",
    "unmatched": "Not found",
    "failed": "Failed",
    "missing": "File missing",
}


def status_of(item: LibraryTrack) -> str:
    if item.status in ("downloaded", "review", "local") and not item.has_file:
        return "missing"
    return item.status


def reveal_in_finder(path: pathlib.Path) -> None:
    if sys.platform == "darwin" and path.exists():
        subprocess.run(["open", "-R", str(path)], check=False)
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))


def _human_size(size: int) -> str:
    return f"{size / 1000**3:.1f} GB" if size >= 1000**3 else f"{size / 1000**2:.0f} MB"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Synclassic")
        self.resize(1180, 740)
        self.setMinimumSize(900, 560)
        self.library_path = app_dir() / "library.db"
        self.library = Library(self.library_path)
        self.job = None  # the running background update, if any
        self.current_key: object = None  # selected source: playlist id, ATTENTION or IPOD
        self.reader_bridge = FullReaderBridge(self)
        self.ipod = None  # the connected iPod, if any
        self._ipod_root = None
        self.ipod_contents = None  # what's on it (synclassic.ipod.browse.Contents), loaded in the background
        self.on_ipod_keys: set[str] = set()  # library songs that are on the connected iPod
        self._backed_up: set = set()  # iPods backed up this session (edits back up once per session)
        self._pending_key = None  # a source to select as soon as it appears (e.g. a new iPod playlist)
        self._playing_key = None
        self.player = Player(self)
        self.player.track_changed.connect(self._track_changed)
        self.player.position_changed.connect(self._position_changed)
        self.player.playing_changed.connect(self._playing_changed)
        self.player.error.connect(self.say)
        self.player.finished_item.connect(self._finished_playing)
        self.player.track_changed.connect(self._lastfm_now_playing)
        self.player.track_changed.connect(self._virtual_ipod_track)
        self.player.position_changed.connect(lambda position, duration: self.ipod_graphic.set_position(position, duration))
        self.player.playing_changed.connect(lambda playing: self.ipod_graphic.set_playing(playing))
        self.player.counted.connect(lambda item: self._lastfm_send_plays())
        self.mini_player = None
        self.menu_bar_player = None
        self._syncing = False
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(40)
        self._spin_timer.timeout.connect(self._spin)
        self._downloading_episodes: set[int] = set()
        self._cover_cache: dict[int, tuple[float, object]] = {}

        self._build_actions()
        self._build_menus()
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_toolbar())
        layout.addWidget(self._build_body(), 1)
        layout.addWidget(self._build_bottom_bar())
        self.setCentralWidget(central)

        # Refresh views at most a few times per second while downloads report progress.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self.refresh)
        # Failed downloads that look like a hiccup get another go by themselves after a while.
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._retry_failed_now)
        self._retry_attempts: dict[int, int] = {}  # song id -> how many times it was retried by itself
        self._retried_ids: set[int] = set()  # the songs the last retry job tried
        # Notice when an iPod is plugged in or ejected.
        self._ipod_timer = QTimer(self)
        self._ipod_timer.setInterval(3000)
        self._ipod_timer.timeout.connect(self._detect_ipod)
        self._ipod_timer.start()
        self._detect_ipod()

        self.theme_changed()
        self.refresh()
        self._apply_menu_bar_player()
        self._restore_window()
        self._check_failed_retries()

    # --- actions and menus ---------------------------------------------------------------------

    def _build_actions(self) -> None:
        def action(text, slot, shortcut=None, tip=None):
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut:
                act.setShortcut(shortcut)
            if tip:
                act.setToolTip(tip)
            return act

        self.add_action = action("Add Playlists…", self.add_playlists, QKeySequence.StandardKey.New)
        self.subscribe_action = action("Subscribe to Podcast…", self.subscribe_podcast, None,
                                       "Find a podcast, or paste its feed address")
        self.podcasts_update_action = action("Update Podcasts", lambda: self.update_podcasts(), None,
                                             "Check every podcast for new episodes and download them")
        self.update_action = action("Update All", lambda: self.start_update(None), QKeySequence("Ctrl+R"),
                                    "Check every playlist for new songs and download them")
        self.stop_action = action("Stop", self.stop_job, QKeySequence("Ctrl+."))
        self.stop_action.setEnabled(False)
        self.sync_action = action("Sync iPod", self.sync_ipod, QKeySequence("Ctrl+Shift+S"),
                                  "Put your playlists on your iPod (shows what will change first)")
        self.update_sync_action = action("Update && Sync Everything", self.update_and_sync, QKeySequence("Ctrl+Shift+U"),
                                         "Check every playlist on Spotify, download what's new, then sync your iPod")
        self.ipod_action = action("Check iPod", self.check_ipod, None,
                                  "Read your iPod and check that Synclassic can manage it (changes nothing)")
        self.eject_action = action("Eject iPod", self.eject_ipod, QKeySequence("Ctrl+E"))
        self.new_ipod_playlist_action = action("New Playlist on iPod…", lambda: self.new_ipod_playlist([]),
                                               QKeySequence("Ctrl+Shift+N"))
        self.import_ipod_playlist_action = action("Import Playlist to iPod…", self.import_ipod_playlist)
        self.info_action = action("Get Info", self.get_info, QKeySequence("Ctrl+I"))
        self.backups_action = action("Backups…", self.show_backups)
        self.cleanup_action = action("Clean Up…", self.show_cleanup)
        self.fix_squeaks_action = action("Fix Squeaky Songs…", self.fix_squeaky_songs, None,
                                         "Re-encode songs on the iPod that squeak (AAC not made by Apple's encoder)")
        self.soundcheck_action = action("Sound Check for Other Songs…", self.soundcheck_other_songs, None,
                                        "Measure songs Synclassic didn't add so Sound Check evens them out too")
        self.lyrics_action = action("Get Lyrics…", self.get_lyrics, None,
                                    "Fill in lyrics for songs that don't have them, on this Mac and on the iPod")
        self.info_fill_action = action("Fill In Genres && Years…", self.fill_in_info, None,
                                       "Look up missing genres and years for songs on this Mac and on the iPod")
        self.audiobooks_action = action("Add Audiobooks…", self.add_audiobooks, None,
                                        "Copy audiobooks (.m4b) to the iPod's Audiobooks menu")
        self.extras_action = action("Contacts, Calendars && Notes…", self.show_extras, None,
                                    "Put contacts, calendars and notes on the iPod (Extras menu)")
        self.smart_action = action("Smart Playlists…", self.choose_smart_playlists, None,
                                   "Recently Added, Top 25 Most Played and more, kept up to date by the iPod")
        self.fix_art_action = action("Fix Album Art…", self.show_fix_art, None,
                                     "Find missing or pixelated covers on the iPod and put sharp ones on")
        self.tidy_action = action("Tidy My iPod…", self.tidy_ipod, None,
                                  "One pass: check the iPod, then add missing lyrics, genres, years and album art")
        self.scrobble_action = action("Scrobble to Last.fm", lambda: self.scrobble_now())
        self.folder_action = action("Show Music Folder", lambda: reveal_in_finder(load_settings().music_path))
        self.settings_action = action("Settings…", self.open_settings, QKeySequence.StandardKey.Preferences)
        self.play_action = action("Play", lambda: self.play_pause(), QKeySequence(Qt.Key.Key_Space))
        self.next_action = action("Next Song", lambda: self.player.next(), QKeySequence("Ctrl+Right"))
        self.previous_action = action("Previous Song", lambda: self.player.previous(), QKeySequence("Ctrl+Left"))
        self.shuffle_action = action("Shuffle", lambda: self._set_shuffle(self.shuffle_action.isChecked()))
        self.shuffle_action.setCheckable(True)
        self.repeat_action = action("Repeat: Off", lambda: self._cycle_repeat())
        self.mini_action = action("Mini Player", lambda: self.show_mini_player(), QKeySequence("Ctrl+Shift+M"))
        self.log_action = action("Show Activity", self._toggle_log, QKeySequence("Ctrl+L"))
        self.log_action.setCheckable(True)
        self.add_songs_action = action("Add Songs from Your Mac…", lambda: self.add_own_songs(), QKeySequence("Ctrl+O"),
                                       "Songs you have (on this Mac or an external drive) into a playlist, without copying")
        self.new_playlist_action = action("New Playlist…", lambda: self.new_playlist_from([]), QKeySequence("Ctrl+N"),
                                          "A playlist of your own: add songs to it from any playlist (right-click)")
        self.karaoke_action = action("Lyrics", lambda: self._toggle_now_playing("lyrics"), QKeySequence("Ctrl+Shift+L"),
                                     "The playing song's lyrics, following along (karaoke)")
        self.karaoke_action.setCheckable(True)
        self.visualizer_action = action("Visualizer", lambda: self._toggle_now_playing("visualizer"),
                                        QKeySequence("Ctrl+T"), "Bars that move with the playing song")
        self.visualizer_action.setCheckable(True)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("File")
        for act in (self.add_action, self.add_songs_action, self.new_playlist_action, self.subscribe_action, None, self.update_action, self.podcasts_update_action, self.stop_action, None, self.folder_action,
                    self.tidy_action, self.fix_art_action, self.lyrics_action, self.info_fill_action, None,
                    self.settings_action):
            file_menu.addSeparator() if act is None else file_menu.addAction(act)
        ipod_menu = bar.addMenu("iPod")
        for act in (self.update_sync_action, self.sync_action, None, self.new_ipod_playlist_action, self.smart_action,
                    self.audiobooks_action, self.extras_action,
                    self.import_ipod_playlist_action, self.info_action, None, self.scrobble_action, None,
                    self.backups_action, self.cleanup_action, self.tidy_action, self.fix_art_action, self.lyrics_action,
                    self.info_fill_action, self.soundcheck_action, self.fix_squeaks_action, self.ipod_action, None,
                    self.eject_action):
            ipod_menu.addSeparator() if act is None else ipod_menu.addAction(act)
        controls = bar.addMenu("Controls")
        for act in (self.play_action, self.next_action, self.previous_action, None, self.shuffle_action, self.repeat_action,
                    None, self.mini_action):
            controls.addSeparator() if act is None else controls.addAction(act)
        view_menu = bar.addMenu("View")
        view_menu.addAction(self.karaoke_action)
        view_menu.addAction(self.visualizer_action)
        style_menu = view_menu.addMenu("Visualizer Style")
        from PySide6.QtGui import QActionGroup

        group = QActionGroup(self)
        self.visualizer_styles = {}
        for value, text in (("milkdrop", "MilkDrop (Winamp)"), ("bars", "Bars")):
            act = style_menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(load_settings().visualizer == value)
            act.triggered.connect(lambda _=False, v=value: self.set_visualizer_style(v))
            group.addAction(act)
            self.visualizer_styles[value] = act
        view_menu.addSeparator()
        view_menu.addAction(self.log_action)
        help_menu = bar.addMenu("Help")
        walkthrough = QAction("Show Welcome Walkthrough…", self)
        walkthrough.triggered.connect(self.show_walkthrough)
        help_menu.addAction(walkthrough)
        updates = QAction("Check for Updates…", self)
        updates.triggered.connect(lambda: self.check_for_updates(quiet=False))
        help_menu.addAction(updates)
        report = QAction("Report a Problem…", self)
        report.triggered.connect(self.report_problem)
        help_menu.addAction(report)
        about = QAction("About Synclassic", self)
        about.triggered.connect(lambda: QMessageBox.about(
            self, "About Synclassic",
            f"<b>Synclassic {__version__}</b><br>Your playlists on your iPod.<br><br>"
            "Made with &lt;3 by <a href='https://kerthmfy.github.io/thegoat/'>kerthmfy</a>"))
        help_menu.addAction(about)

    # --- layout -----------------------------------------------------------------------------

    def _glossy(self, symbol: str, label: str, action: QAction, diameter: int = 34) -> GlossyButton:
        button = GlossyButton(symbol, label, diameter)
        button.clicked.connect(action.trigger)
        button.setToolTip(action.toolTip() or label)
        button.setEnabled(action.isEnabled())
        action.changed.connect(lambda: button.setEnabled(action.isEnabled()))
        return button

    def _build_toolbar(self) -> QWidget:
        bar = GradientBar("toolbar_top", "toolbar_bottom", line_at_bottom=True)
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(4)
        from PySide6.QtWidgets import QSlider

        self.prev_button = self._glossy("prev", "", self.previous_action, 30)
        self.play_button = self._glossy("play", "", self.play_action, 40)
        self.next_button = self._glossy("next", "", self.next_action, 30)
        for button in (self.prev_button, self.play_button, self.next_button):
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        volume = QHBoxLayout()
        volume.setSpacing(3)
        quiet, loud = QLabel(), QLabel()
        self._speakers = (quiet, loud)
        for label in (quiet, loud):
            label.setStyleSheet("background: transparent;")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(80)
        self.volume.setObjectName("volume")  # styled by the theme
        self.volume.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.volume.valueChanged.connect(self.player.set_volume)
        volume.addWidget(quiet)
        volume.addWidget(self.volume)
        volume.addWidget(loud)
        row.addSpacing(6)
        row.addLayout(volume)
        row.addSpacing(18)
        for symbol, label, act in (("plus", "Add", self.add_action), ("refresh", "Update", self.update_action),
                                   ("stop", "Stop", self.stop_action)):
            row.addWidget(self._glossy(symbol, label, act, 30))
        row.addStretch(1)
        self.lcd = LcdDisplay()
        self.lcd.setMaximumWidth(460)
        self.lcd.seek.sliderReleased.connect(lambda: self.player.seek(self.lcd.seek.value()))
        row.addWidget(self.lcd)
        row.addStretch(1)
        self.search = QLineEdit()
        self.search.setProperty("search", True)
        self.search.setPlaceholderText("Search")
        self.search.setMinimumWidth(110)  # narrows in a small window
        self.search.setMaximumWidth(170)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._apply_search())
        search_box = QVBoxLayout()
        search_box.setSpacing(2)
        search_box.addStretch(1)
        search_box.addWidget(self.search)
        caption = QLabel("Search")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        small = QFont(caption.font())
        small.setPixelSize(10)
        caption.setFont(small)
        caption.setStyleSheet("background: transparent;")
        search_box.addWidget(caption)
        row.addLayout(search_box)
        row.addSpacing(6)
        self.update_sync_button = self._glossy("sync", "Update & Sync", self.update_sync_action, 36)
        self.update_sync_button.clicked.disconnect()  # a click asks what to do (the menu below)
        self.update_sync_button.clicked.connect(
            lambda: self.update_sync_menu().exec(self.update_sync_button.mapToGlobal(self.update_sync_button.rect().bottomLeft())))
        self.update_sync_button.setToolTip("Choose: sync the iPod now, or update and sync one playlist or everything")
        row.addWidget(self.update_sync_button)
        # The LCD is the status display; these names are what the rest of the window updates.
        self.status_label = self.lcd.primary
        self.progress = self.lcd.bar
        return bar

    def _build_body(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)

        self.sidebar = SourceList()
        self.sidebar.accepts_drop = self._accepts_song_drop
        self.sidebar.songs_dropped.connect(self._songs_dropped)
        self.sidebar.setHeaderHidden(True)
        self.sidebar.setRootIsDecorated(False)
        self.sidebar.setIndentation(0)
        self.sidebar.setItemDelegate(SourceListDelegate(self.sidebar))
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setMinimumWidth(190)
        self.sidebar.setObjectName("sourceList")
        self.sidebar.currentItemChanged.connect(self._sidebar_changed)
        self.sidebar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sidebar.customContextMenuRequested.connect(self._sidebar_menu)
        source_column = QWidget()
        source_column.setObjectName("sourceColumn")
        source_column.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        column = QVBoxLayout(source_column)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.sidebar, 1)
        self.artwork_title = QLabel("  Now Playing")
        self.artwork_title.setFixedHeight(20)
        self.artwork_title.setObjectName("artworkTitle")
        self.artwork = QLabel()
        self.artwork.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artwork.setMinimumHeight(150)
        self.artwork.setStyleSheet("background: #1f1f1f;")
        for widget in (self.artwork_title, self.artwork):
            widget.hide()
            column.addWidget(widget)
        splitter.addWidget(source_column)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Thin strip above the song list: playlist name, where it comes from, Update.
        self.header_strip = GradientBar("strip_top", "strip_bottom", line_at_bottom=True)
        strip = QHBoxLayout(self.header_strip)
        strip.setContentsMargins(12, 5, 10, 5)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.title = QLabel()
        title_font = QFont(self.font())
        title_font.setPixelSize(15)
        title_font.setBold(True)
        self.title.setFont(title_font)
        self.subtitle = QLabel()
        self.subtitle.setProperty("role", "dim")
        self.subtitle.setStyleSheet("font-size: 11px;")
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for label in (self.title, self.subtitle):
            label.setStyleSheet(label.styleSheet() + "background: transparent;")
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        strip.addLayout(text, 1)
        self.update_one = QPushButton("Update Playlist")
        self.update_one.clicked.connect(self._update_current)
        strip.addWidget(self.update_one)
        self.update_sync_one = QPushButton("Update && Sync")
        self.update_sync_one.setToolTip("Update this playlist, then sync just it to the iPod "
                                        "(your other playlists on the iPod stay as they are)")
        self.update_sync_one.clicked.connect(lambda: (p := self._current_playlist()) and self.update_and_sync_playlist(p))
        self.update_sync_one.hide()
        strip.addWidget(self.update_sync_one)
        self.subscribe_button = QPushButton("Subscribe…")
        self.subscribe_button.clicked.connect(self.subscribe_action.trigger)
        self.podcasts_button = QPushButton("Update Podcasts")
        self.podcasts_button.clicked.connect(self.podcasts_update_action.trigger)
        for button in (self.subscribe_button, self.podcasts_button):
            button.hide()
            strip.addWidget(button)
        right_layout.addWidget(self.header_strip)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName("note")
        right_layout.addWidget(self.note)

        self.table = LibrarySongList()
        self.table.reorder_requested.connect(self.reorder_songs)
        self.table.files_dropped.connect(self.add_own_songs)
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setHeaderLabels(["#", "Name", "Artist", "Album", "Time", "Status", "", "Rating"])
        self.table.setItemDelegateForColumn(5, StatusPillDelegate(self.table))
        self.stars = StarRatingDelegate(self.table)
        self.stars.rated.connect(lambda index, stars: self.rate_songs(index.data(Qt.ItemDataRole.UserRole + 21), stars))
        self.table.setItemDelegateForColumn(7, self.stars)
        self.stars.attach(self.table)
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3):  # drag their edges to resize (remembered)
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            header.resizeSection(column, 160)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(5, 118)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(6, 28)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(7, StarRatingDelegate.WIDTH)
        self.table.headerItem().setToolTip(6, "On your iPod")
        self.table.itemDoubleClicked.connect(lambda *_: self._library_double_clicked())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)  # 0
        self.stack.addWidget(self._build_empty_page())  # 1
        self.stack.addWidget(self._build_ipod_page())  # 2
        self.ipod_songs = SongTable()
        self.stack.addWidget(self.ipod_songs)  # 3: Music / Podcasts / an iPod playlist
        self.albums_page = AlbumsPage()
        self.stack.addWidget(self.albums_page)  # 4
        self.artists_page = BrowserPage("Artist", "artist")
        self.stack.addWidget(self.artists_page)  # 5
        self.genres_page = BrowserPage("Genre", "genre")
        self.stack.addWidget(self.genres_page)  # 6
        self.podcasts_page = PodcastsPage()
        self.podcasts_page.episode_activated.connect(self._play_episode)
        self.podcasts_page.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.podcasts_page.customContextMenuRequested.connect(self._podcasts_menu)
        self.stack.addWidget(self.podcasts_page)  # 7
        from synclassic.gui.stats_view import StatsPage

        self.stats_page = StatsPage()
        self.stats_page.rewind_requested.connect(self.show_rewind)
        self.stack.addWidget(self.stats_page)  # 8
        from synclassic.gui.store_view import FindMusicPage

        self.find_page = FindMusicPage(lambda: load_settings().store_country, self._in_library)
        self.find_page.get_song.connect(self.get_store_song)
        self.find_page.get_album.connect(self.get_store_album)
        self.find_page.add_files.connect(self.add_own_songs)
        self.stack.addWidget(self.find_page)  # 9
        for table in self._ipod_tables():
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda pos, t=table: self._ipod_song_menu(t, pos))
            table.delete_pressed.connect(lambda t=table: self._delete_pressed(t))
            table.stars.rated.connect(lambda index, stars, t=table: self._rate_ipod_songs(t, index, stars))
        self.ipod_songs.reorder_requested.connect(self._reorder)
        for table in self._ipod_tables():
            table.doubleClicked.connect(lambda index, t=table: self._play_from_table(t, index.row()))
            table.horizontalHeader().sectionResized.connect(
                lambda column, _old, width, t=table: self._match_song_columns(t, column, width))
        from synclassic.gui.now_playing import NowPlayingPanel

        self.now_playing = NowPlayingPanel()
        self.now_playing.seek_requested.connect(self.player.seek)
        self.now_playing.reload_requested.connect(lambda: self._load_now_playing(self.player.current))
        self.content = QStackedWidget()  # the views, or Lyrics / Visualizer over them
        self.content.addWidget(self.stack)
        self.content.addWidget(self.now_playing)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setPlaceholderText("Activity will show here.")
        self.log.setObjectName("log")
        self.log.setMinimumHeight(60)
        self.log_split = QSplitter(Qt.Orientation.Vertical)  # drag the line above the log to resize it
        self.log_split.setObjectName("logSplit")
        self.log_split.addWidget(self.content)
        self.log_split.addWidget(self.log)
        self.log_split.setCollapsible(0, False)
        self.log_split.setCollapsible(1, False)
        self.log_split.setStretchFactor(0, 1)
        self.log_split.setSizes([520, 130])
        self.log.hide()
        right_layout.addWidget(self.log_split, 1)

        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([230, 950])
        self.body_split = splitter
        return splitter

    def _build_empty_page(self) -> QWidget:
        from synclassic.gui.icon import paint_logo

        page = QWidget()
        page.setObjectName("welcomePage")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(page)
        layout.addStretch(1)
        logo = QLabel()
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(round(128 * ratio), round(128 * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        paint_logo(painter, 128)
        painter.end()
        logo.setPixmap(pixmap)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo)
        layout.addSpacing(6)
        welcome = QLabel("Add your first playlist")
        welcome.setObjectName("welcomeTitle")
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(welcome)
        layout.addSpacing(10)
        steps = QWidget()
        steps.setObjectName("welcomeSteps")
        rows = QVBoxLayout(steps)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        for number, text in ((1, "<b>Add</b> a playlist: paste its link."),
                             (2, "<b>Update</b>: every song gets downloaded, with its cover and lyrics."),
                             (3, "<b>Sync</b>: plug in your iPod and click Update &amp; Sync.")):
            row = QHBoxLayout()
            badge = QLabel(str(number))
            badge.setObjectName("welcomeNumber")
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line = QLabel(text)
            line.setObjectName("welcomeText")
            step_font = QFont(line.font())
            step_font.setPixelSize(13)  # set here, not in the stylesheet, so the wrapped height is measured right
            line.setFont(step_font)
            line.setWordWrap(True)
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(line, 1)
            rows.addLayout(row)
        steps.setFixedWidth(430)
        steps.setFixedHeight(rows.heightForWidth(430))  # room for the lines that wrap
        layout.addWidget(steps, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(16)
        add_button = QPushButton("Add Playlists…")
        add_button.setProperty("aqua", True)
        add_button.clicked.connect(self.add_playlists)
        layout.addWidget(add_button, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(2)
        return page

    def _build_ipod_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("ipodPage")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        centred = QHBoxLayout(page)
        centred.setContentsMargins(16, 18, 16, 12)
        column = QWidget()
        column.setMaximumWidth(920)  # don't stretch the boxes across a big screen
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # Centred by space on both sides (not by alignment, which would stop the button rows from
        # telling the page how tall they are once they wrap).
        centred.addStretch(1)
        centred.addWidget(column, 1000)
        centred.addStretch(1)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        from synclassic.gui.sounds import play_tick
        from synclassic.gui.virtual_ipod import VirtualIPod

        self.ipod_graphic = VirtualIPod()
        self.ipod_graphic.setFixedSize(240, 392)
        self.ipod_graphic.tick = play_tick
        self.ipod_graphic.play_requested.connect(self._play_ipod_songs)
        self.ipod_graphic.toggle_requested.connect(self.play_pause)
        self.ipod_graphic.next_requested.connect(lambda: self.player.next())
        self.ipod_graphic.previous_requested.connect(lambda: self.player.previous())
        self.ipod_graphic.cover_for = self._cover_image
        top.addWidget(self.ipod_graphic, 0, Qt.AlignmentFlag.AlignTop)
        top.addSpacing(18)
        info = QVBoxLayout()
        self.ipod_picker = QComboBox()  # only shown when more than one iPod is connected
        self.ipod_picker.setToolTip("More than one iPod is connected: choose which one to see and sync")
        self.ipod_picker.activated.connect(self._ipod_picked)
        self.ipod_picker.hide()
        info.addWidget(self.ipod_picker)
        self.ipod_name = QLabel("iPod")
        name_font = QFont(self.font())
        name_font.setPixelSize(20)
        name_font.setBold(True)
        self.ipod_name.setFont(name_font)
        info.addWidget(self.ipod_name)
        summary = QFrame()
        summary.setObjectName("summary")

        form = QVBoxLayout(summary)
        form.setContentsMargins(14, 10, 14, 10)
        self.ipod_details = QLabel("")
        self.ipod_details.setTextFormat(Qt.TextFormat.RichText)
        self.ipod_details.setWordWrap(True)
        self.ipod_details.setStyleSheet("background: transparent;")
        form.addWidget(self.ipod_details)
        info.addWidget(summary)
        buttons = FlowRow()  # rows of buttons wrap in a narrow window instead of being cut off
        from PySide6.QtWidgets import QCheckBox

        self.rockbox_box = QCheckBox("Sync for Rockbox instead of Apple's firmware")
        self.rockbox_box.setToolTip("This iPod has Rockbox. Synclassic can sync for Rockbox (songs in folders, "
                                    "playlists as .m3u8) or for Apple's firmware.")
        self.rockbox_box.toggled.connect(self._rockbox_toggled)
        self.rockbox_box.hide()
        self.ipod_sync_button = QPushButton("Update && Sync")
        self.ipod_sync_button.setProperty("aqua", True)
        self.ipod_sync_button.setMinimumWidth(130)
        self.ipod_sync_button.clicked.connect(self.update_and_sync)
        sync_only = QPushButton("Sync Only")
        sync_only.clicked.connect(lambda: self.sync_ipod())
        check = QPushButton("Check iPod")
        check.clicked.connect(self.check_ipod)
        eject = QPushButton("Eject")
        eject.clicked.connect(self.eject_ipod)
        buttons.addWidget(self.ipod_sync_button)
        buttons.addWidget(sync_only)
        buttons.addWidget(check)
        buttons.addWidget(eject)
        info.addWidget(buttons)
        choices = FlowRow()
        self.ipod_choice_label = QLabel("")
        self.ipod_choice_label.setProperty("role", "dim")
        choose = QPushButton("Choose Playlists…")
        choose.setToolTip("Which playlists go on this iPod, and how big its songs are")
        choose.clicked.connect(self.choose_ipod_playlists)
        choices.addWidget(self.ipod_choice_label)
        choices.addWidget(choose)
        info.addWidget(choices)
        info.addWidget(self.rockbox_box)
        maintenance = FlowRow()
        for text, slot in (("Tidy Up…", self.tidy_ipod), ("Backups…", self.show_backups),
                           ("Clean Up…", self.show_cleanup), ("Fix Album Art…", self.show_fix_art)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            maintenance.addWidget(button)
        self.scrobble_button = QPushButton("Scrobble Now")
        self.scrobble_button.setToolTip("Send the plays logged on your iPod to Last.fm")
        self.scrobble_button.clicked.connect(lambda: self.scrobble_now())
        maintenance.addWidget(self.scrobble_button)
        info.addWidget(maintenance)
        details_box = QFrame()
        details_box.setObjectName("details")

        details_layout = QVBoxLayout(details_box)
        details_layout.setContentsMargins(14, 8, 14, 8)
        details_title = QLabel("<b>Technical Details</b>")
        details_title.setStyleSheet("background: transparent;")
        self.ipod_tech = QLabel("")
        self.ipod_tech.setTextFormat(Qt.TextFormat.RichText)
        self.ipod_tech.setWordWrap(True)
        self.ipod_tech.setObjectName("ipodTech")
        self.ipod_tech.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(details_title)
        details_layout.addWidget(self.ipod_tech)
        info.addWidget(details_box)
        top.addLayout(info, 1)
        layout.addLayout(top)
        layout.addSpacing(14)
        self.capacity = CapacityBar()
        layout.addWidget(self.capacity)
        layout.addStretch(1)
        scroll = QScrollArea()  # a small window scrolls the page instead of cutting it off
        scroll.setObjectName("ipodScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _build_bottom_bar(self) -> QWidget:
        bar = GradientBar("bottombar_top", "bottombar_bottom", line_at_bottom=False)
        bar.setFixedHeight(30)
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 3, 8, 3)

        def square(text: str, tip: str, slot) -> QPushButton:
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setFixedSize(28, 22)
            button.setProperty("role", "bottomButton")  # styled by the theme
            button.clicked.connect(slot)
            return button

        row.addWidget(square("+", "Add playlists", self.add_playlists))
        row.addWidget(square("⚙", "Settings", self.open_settings))
        row.addWidget(square("▤", "Show music folder", self.folder_action.trigger))
        row.addSpacing(10)
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QIcon

        from synclassic.gui.widgets import control_pixmap

        self.shuffle_button = square("", "Shuffle", lambda: self.shuffle_action.trigger())
        self.shuffle_button.setCheckable(True)

        self.repeat_button = square("", "Repeat: Off", lambda: self.repeat_action.trigger())
        self.repeat_button.setCheckable(True)

        self.karaoke_button = square("", "Lyrics (karaoke)", lambda: self.karaoke_action.trigger())
        self.visualizer_button = square("", "Visualizer", lambda: self.visualizer_action.trigger())
        for button in (self.shuffle_button, self.repeat_button, self.karaoke_button, self.visualizer_button):
            button.setIconSize(QSize(16, 16))
        for button in (self.karaoke_button, self.visualizer_button):
            button.setCheckable(True)
        for button in (self.shuffle_button, self.repeat_button):
            row.addWidget(button)
        row.addSpacing(6)
        for button in (self.karaoke_button, self.visualizer_button):
            row.addWidget(button)
        row.addStretch(1)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("summaryLabel")
        row.addWidget(self.summary_label)
        row.addStretch(1)
        self.log_button = square("≡", "Show activity", lambda: self.log_action.trigger())
        row.addWidget(self.log_button)
        return bar

    def _toggle_log(self) -> None:
        self.log.setVisible(self.log_action.isChecked())

    # --- refreshing views ---------------------------------------------------------------------

    def schedule_refresh(self) -> None:
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def sidebar_entries(self) -> list[str]:
        """Source list entries (not headings), as shown: 'Name' or 'Name (count)'."""
        entries = []
        for i in range(self.sidebar.topLevelItemCount()):
            item = self.sidebar.topLevelItem(i)
            if not item.data(0, SECTION_ROLE):
                count = item.data(0, COUNT_ROLE)
                entries.append(item.text(0) + (f" ({count})" if count else ""))
        return entries

    def _add_section(self, title: str) -> None:
        item = QTreeWidgetItem([title])
        item.setData(0, SECTION_ROLE, True)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.sidebar.addTopLevelItem(item)

    def _add_source(self, text: str, key, icon: str, count=None, tip: str = "", depth: int = 0) -> None:
        item = QTreeWidgetItem([text])
        item.setData(0, Qt.ItemDataRole.UserRole, key)
        item.setData(0, ICON_ROLE, icon)
        item.setData(0, DEPTH_ROLE, depth)
        if count:
            item.setData(0, COUNT_ROLE, count)
        if tip:
            item.setToolTip(0, tip)
        self.sidebar.addTopLevelItem(item)

    def refresh(self) -> None:
        playlists = self.library.playlists()
        all_tracks = self.library.tracks_in_playlists()
        attention = [i for i in all_tracks if i.status in ATTENTION_STATUSES]

        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        self._add_section("Library")
        self._add_source("Find Music", FIND, "search", tip="Search songs and albums and get them")
        self._add_source("Podcasts", PODCASTS, "podcasts", self._podcasts().new_count() or None,
                         "Podcasts you subscribe to (the number: new episodes)")
        self._add_source("Listening Stats", STATS, "stats", tip="Your most played songs, artists and albums")
        if attention:
            self._add_source("Needs Attention", ATTENTION, "attention", len(attention),
                             "Songs that weren't found or might be the wrong version")
        if playlists or self.ipod is None:
            self._add_section("Playlists")
        for playlist in playlists:
            counts = self.library.counts(playlist)
            total = sum(counts.values())
            ready = counts.get("downloaded", 0) + counts.get("review", 0) + counts.get("local", 0)
            waiting = total - ready
            icon = {"store-album": "albums", "store-songs": "music"}.get(playlist.spec.kind, "playlist")
            self._add_source(playlist.name, playlist.id, icon, waiting or None,
                             f"{ready} of {total} songs ready · {playlist.spec.describe()}")
        if self.ipod is not None:
            self._add_section("Devices")
            contents = self.ipod_contents
            self._add_source(contents.name if contents else self.ipod.name, IPOD,
                             "syncing" if self._syncing else "ipod", None, str(self.ipod.root))
            if contents is not None:
                self._add_source("Music", ("ipod", "music"), "music", depth=1)
                self._add_source("Albums", ("ipod", "albums"), "albums", depth=1)
                self._add_source("Artists", ("ipod", "artists"), "artists", depth=1)
                self._add_source("Genres", ("ipod", "genres"), "genres", depth=1)
                if contents.songs_of_kind("podcast"):
                    self._add_source("Podcasts", ("ipod", "podcasts"), "podcasts", depth=1)
                if contents.songs_of_kind("audiobook"):
                    self._add_source("Audiobooks", ("ipod", "audiobooks"), "music", depth=1)
                for playlist in contents.playlists:
                    tip = "Smart playlist" if playlist.smart else ("Managed by Synclassic" if playlist.synclassic else "")
                    self._add_source(playlist.name, ("ipodpl", playlist.id), "smart" if playlist.smart else "playlist",
                                     tip=tip, depth=1)
        # Keep the selection (or select the one asked for, once it exists).
        target = None
        first = None
        pending = None
        for i in range(self.sidebar.topLevelItemCount()):
            item = self.sidebar.topLevelItem(i)
            if item.data(0, SECTION_ROLE):
                continue
            first = first or item
            if item.data(0, Qt.ItemDataRole.UserRole) == self.current_key:
                target = item
            if self._pending_key is not None and item.data(0, Qt.ItemDataRole.UserRole) == self._pending_key:
                pending = item
        if pending is not None:
            target = pending
            self._pending_key = None
        if target is None and (playlists or self.ipod is not None):
            target = first  # with nothing to show yet (no playlists, no iPod), the welcome page shows
        if target is not None:
            self.sidebar.setCurrentItem(target)
            self.current_key = target.data(0, Qt.ItemDataRole.UserRole)
        else:
            self.current_key = None
        self.sidebar.blockSignals(False)
        self._show_current(attention)

        songs = len(all_tracks)
        hours = sum((i.track.duration_ms or 0) for i in all_tracks) / 3_600_000
        size = sum(pathlib.Path(i.file_path).stat().st_size for i in all_tracks if i.has_file)
        self.summary_label.setText(
            f"{len(playlists)} playlists, {songs} songs, {hours:.1f} hours, {_human_size(size)}" if songs else ""
        )
        if self.job is None:
            self._idle_lcd()
            find_page = getattr(self, "find_page", None)
            if find_page is not None:
                find_page.refresh_states()  # "Downloaded" on what just arrived, or try again
        self._update_scrobble_count()

    def _idle_lcd(self) -> None:
        if self.lcd.bar.isVisible():
            return
        item = self.player.current
        if item is not None:
            self.lcd.show_now_playing(item.title, item.line)
            return
        if not self.status_label.text() or self.status_label.text() in ("Ready", "Synclassic"):
            self.status_label.setText("Synclassic")
        ipod = f"{self.ipod.name} connected" if self.ipod is not None else "No iPod connected"
        self.lcd.secondary.setText(f"{ipod}")

    def _sidebar_changed(self, current, previous) -> None:
        if current is not None and current.data(0, SECTION_ROLE):
            return
        self._close_now_playing()
        self.current_key = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        self._show_current()

    def _current_playlist(self) -> LibraryPlaylist | None:
        if self.current_key in SPECIAL:
            return None
        return next((p for p in self.library.playlists() if p.id == self.current_key), None)

    def _show_current(self, attention: list[LibraryTrack] | None = None) -> None:
        self.update_sync_one.hide()  # only for a playlist, with an iPod connected (below)
        if self.current_key is None:
            self.stack.setCurrentIndex(1)
            self.header_strip.hide()
            self.note.hide()
            return
        if self.current_key == IPOD:
            self.header_strip.hide()
            self.note.hide()
            self.stack.setCurrentIndex(2)
            self._show_ipod()
            return
        if isinstance(self.current_key, tuple):
            self._show_podcast_buttons(False)
            self._show_ipod_view(self.current_key)
            return
        if self.current_key == PODCASTS:
            self._show_podcasts()
            return
        if self.current_key == FIND:
            self._show_podcast_buttons(False)
            self.header_strip.show()
            self.note.hide()
            self.update_one.hide()
            self.title.setText("Find Music")
            self.subtitle.setText("Songs and albums from around the world · Get them, and they download and go on "
                                  "your iPod")
            self.stack.setCurrentIndex(9)
            self.find_page.query.setFocus()
            return
        if self.current_key == STATS:
            self._show_podcast_buttons(False)
            self.header_strip.show()
            self.note.hide()
            self.update_one.hide()
            self.title.setText("Listening Stats")
            self.subtitle.setText("Most played: the last 7 or 30 days (from plays Synclassic records), or all time on "
                                  "your iPod")
            contents = self.ipod_contents
            self.stats_page.set_ipod_songs(list(contents.songs.values()) if contents else None)
            self.stack.setCurrentIndex(8)
            return
        self._show_podcast_buttons(False)
        self.header_strip.show()
        self.stack.setCurrentIndex(0)
        self.table.reorderable = False
        if self.current_key == ATTENTION:
            items = attention if attention is not None else [
                i for i in self.library.tracks_in_playlists() if i.status in ATTENTION_STATUSES
            ]
            self.title.setText("Needs Attention")
            self.subtitle.setText("Double-click a song to listen to the choices and pick the right version. "
                                  "Not on YouTube? Right-click → Use My Own File…")
            self.note.hide()
            self.update_one.setText("Search All Again")
            self.update_one.show()
            self.update_one.setEnabled(self.job is None)
        else:
            playlist = self._current_playlist()
            if playlist is None:
                return
            items = self.library.playlist_tracks(playlist)
            self.table.reorderable = True  # drag songs up and down: your order is kept
            self.title.setText(playlist.name)
            minutes = sum((i.track.duration_ms or 0) for i in items) // 60000
            length = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
            from synclassic import destinations

            where = {destinations.BOTH: " · saved to this Mac and the iPod",
                     destinations.IPOD: " · saved to the iPod only"}.get(destinations.of_playlist(playlist), "")
            source = {"spotify": "Spotify playlist", "youtube": "YouTube Music playlist",
                      "soundcloud": "SoundCloud playlist"}.get(playlist.spec.kind, playlist.spec.describe())
            self.subtitle.setText(f"{len(items)} songs · {length} · {source}{where}")  # the link is in the tooltip
            self.note.setText(playlist.note or "")
            self.note.setVisible(bool(playlist.note))
            self.update_one.setText("Update Playlist")
            self.update_one.show()
            self.update_one.setEnabled(self.job is None)
            self.update_sync_one.setVisible(self.ipod is not None)
            self.update_sync_one.setEnabled(self.job is None)
        self._fill_table(items)

    def _fill_table(self, items: list[LibraryTrack]) -> None:
        selected = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.table.selectedItems()}
        scroll = self.table.verticalScrollBar().value()
        self.table.clear()
        rows = []
        ratings = self.library.ratings()
        for number, item in enumerate(items, start=1):
            track = item.track
            state = status_of(item)
            label = STATUS.get(state, state)
            if item.manual and state == "downloaded":
                label = "Your pick"
            on_ipod = item.key in self.on_ipod_keys
            if on_ipod and state == "pending":
                label = "On iPod"  # nothing to download: it's synced from the iPod's copy
            row = QTreeWidgetItem([str(number), track.title, track.artist, track.album,
                                   fmt_time((track.duration_ms or 0) / 1000), label])
            row.setData(0, Qt.ItemDataRole.UserRole, item.id)
            row.setData(7, STARS_ROLE, ratings.get(item.id, 0))
            row.setData(7, Qt.ItemDataRole.UserRole + 21, item.id)
            if on_ipod:
                row.setIcon(6, self._ipod_icon())
                row.setToolTip(6, "On your iPod")
            row.setTextAlignment(0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.setForeground(0, Qt.GlobalColor.gray)
            if self._playing_key == ("lib", item.id):
                row.setIcon(0, self._speaker_icon())
            tip = item.error or item.match_notes or ""
            if tip:
                row.setToolTip(5, tip)
            rows.append(row)
        self.table.addTopLevelItems(rows)
        for row in rows:
            if row.data(0, Qt.ItemDataRole.UserRole) in selected:
                row.setSelected(True)
        self.table.verticalScrollBar().setValue(scroll)
        self._apply_search()

    def _show_ipod_view(self, key: tuple) -> None:
        contents = self.ipod_contents
        if contents is None:
            return
        self.note.hide()
        self.update_one.hide()
        self.header_strip.show()
        kind, which = key
        name = contents.name
        if kind == "ipodpl":
            playlist = next((p for p in contents.playlists if p.id == which), None)
            if playlist is None:
                return
            songs = [contents.songs[i] for i in playlist.song_ids if i in contents.songs]
            self.title.setText(playlist.name)
            what = "smart playlist" if playlist.smart else "playlist"
            managed = " · kept in sync by Synclassic" if playlist.synclassic else ""
            self.subtitle.setText(f"{len(songs)} songs · {self._length(songs)} · {what} on {name}{managed}")
            self.ipod_songs.set_songs(songs, keep_order=True)
            self.ipod_songs.reorderable = self._editable_playlist(playlist) or (playlist.synclassic and not playlist.smart)
            self.stack.setCurrentIndex(3)
        elif which in ("music", "podcasts", "audiobooks"):
            kind_name = {"music": "song", "podcasts": "podcast", "audiobooks": "audiobook"}[which]
            songs = [contents.songs[i] for i in contents.songs_of_kind(kind_name)]
            self.title.setText({"music": "Music", "podcasts": "Podcasts", "audiobooks": "Audiobooks"}[which])
            unit = {"music": "songs", "podcasts": "episodes", "audiobooks": "audiobooks"}[which]
            self.subtitle.setText(f"{len(songs):,} {unit} · {self._length(songs)} · on {name}")
            self.ipod_songs.set_songs(songs)
            self.ipod_songs.reorderable = False
            if which == "music":
                self.ipod_songs.sortByColumn(2, Qt.SortOrder.AscendingOrder)
            self.stack.setCurrentIndex(3)
        elif which == "albums":
            self.title.setText("Albums")
            self.subtitle.setText(f"{len(self.albums_page.grid.albums):,} albums on {name} · click a cover to see its songs")
            self.stack.setCurrentIndex(4)
        elif which in ("artists", "genres"):
            page = self.artists_page if which == "artists" else self.genres_page
            self.title.setText("Artists" if which == "artists" else "Genres")
            self.subtitle.setText(f"{len(page.groups):,} {which} on {name}")
            self.stack.setCurrentIndex(5 if which == "artists" else 6)
        self._apply_search()

    @staticmethod
    def _length(songs) -> str:
        minutes = sum(s.length_ms for s in songs) // 60000
        if minutes >= 24 * 60:
            return f"{minutes / 1440:.1f} days"
        return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"

    # --- managing the iPod -------------------------------------------------------------------------

    def _ipod_tables(self):
        return [self.ipod_songs, self.albums_page.songs, self.artists_page.songs, self.genres_page.songs]

    def _editable_playlist(self, playlist) -> bool:
        return not playlist.smart and not playlist.synclassic

    def _ipod_playlist(self, playlist_id):
        contents = self.ipod_contents
        return next((p for p in contents.playlists if p.id == playlist_id), None) if contents else None

    def _current_ipod_playlist(self):
        key = self.current_key
        if isinstance(key, tuple) and key[0] == "ipodpl" and self.stack.currentIndex() == 3:
            return self._ipod_playlist(key[1])
        return None

    def _why_not_editable(self, playlist) -> str:
        if playlist.smart:
            return f"“{playlist.name}” is a smart playlist: its songs come from its rules."
        return (f"“{playlist.name}” is kept in sync by Synclassic, so changes here would be replaced at the next "
                "sync. Change it where it comes from (Spotify, YouTube Music…), or remove it from Synclassic's "
                "PLAYLISTS.")

    def _ipod_edit(self, text: str, action, select=None, done_message: str = "") -> None:
        """Run a change to the iPod in the background, then reload what's on it."""
        ipod = self.ipod
        if ipod is None:
            return
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        make_backup = ipod.root not in self._backed_up

        def work(task):
            return action(ipod, make_backup)

        def finished(result):
            self._backed_up.add(ipod.root)
            if callable(select):
                key = select(result)
                if key is not None:
                    self._pending_key = key  # selected once the reloaded contents list it
            if done_message:
                message = done_message(result) if callable(done_message) else done_message
                self.say(message)
                # Shown after the window returns to idle (which would otherwise replace it).
                QTimer.singleShot(0, lambda: self.status_label.setText(message))
            self._load_ipod_contents()

        def failed(error):
            box_title = "Couldn't change the iPod"
            QMessageBox.warning(self, box_title, f"{error}\n\nNothing on the iPod was changed.")

        self._run_job(text, work, finished, verb="Saving", on_failed=failed)  # one message, not two

    def _accepts_song_drop(self, key) -> bool:
        if isinstance(key, tuple) and key[0] == "ipodpl":
            playlist = self._ipod_playlist(key[1])
            return playlist is not None and self._editable_playlist(playlist)
        return False

    def _songs_dropped(self, key, ids) -> None:
        playlist = self._ipod_playlist(key[1])
        if playlist is not None:
            self.add_to_ipod_playlist(playlist, ids)

    def add_to_ipod_playlist(self, playlist, ids) -> None:
        from synclassic.ipod import manage

        if not self._editable_playlist(playlist):
            QMessageBox.information(self, "Can't change this playlist", self._why_not_editable(playlist))
            return
        self._ipod_edit(
            f"Adding to “{playlist.name}”…",
            lambda ipod, backup: manage.add_to_playlist(ipod, playlist.id, ids, backup),
            done_message=lambda added: f"Added {added} song{'s' if added != 1 else ''} to “{playlist.name}”",
        )

    def new_ipod_playlist(self, ids) -> None:
        from synclassic.ipod import manage

        if self.ipod is None or self.ipod_contents is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        name, ok = QInputDialog.getText(self, "New Playlist", "Name of the new playlist on your iPod:",
                                        text="untitled playlist")
        if not ok or not name.strip():
            return
        self._ipod_edit(
            "Creating playlist…",
            lambda ipod, backup: manage.create_playlist(ipod, name.strip(), list(ids), backup),
            select=lambda pid: ("ipodpl", pid),
            done_message=f"Made “{name.strip()}” on your iPod",
        )

    def import_ipod_playlist(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        from synclassic.ipod import manage

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import a playlist to your iPod", "", "Playlists (*.m3u8 *.m3u)")
        if not path:
            return

        def done(result):
            parts = [f"{result.matched} already on the iPod"]
            if result.copied:
                parts.append(f"{result.copied} copied")
            if result.missing:
                parts.append(f"{len(result.missing)} not found")
            if result.missing:
                QMessageBox.information(self, "Playlist imported", "Imported: " + ", ".join(parts) + ".\n\nNot found:\n"
                                        + "\n".join(result.missing[:25]) + ("\n…" if len(result.missing) > 25 else ""))
            return "Imported: " + ", ".join(parts)

        self._ipod_edit(
            "Importing playlist…",
            lambda ipod, backup: manage.import_m3u(ipod, pathlib.Path(path), make_backup=backup),
            select=lambda result: ("ipodpl", result.playlist_id),
            done_message=done,
        )

    def _ipod_source_menu(self, key, global_pos) -> None:
        from PySide6.QtWidgets import QFileDialog

        from synclassic.ipod import manage

        if self.ipod_contents is None:
            return
        menu = QMenu(self)
        new = menu.addAction("New Playlist…")
        imp = menu.addAction("Import Playlist (.m3u8)…")
        rename = delete = export = None
        playlist = self._ipod_playlist(key[1]) if isinstance(key, tuple) and key[0] == "ipodpl" else None
        if playlist is not None:
            menu.addSeparator()
            editable = self._editable_playlist(playlist)
            rename = menu.addAction("Rename…")
            delete = menu.addAction("Delete Playlist…")
            rename.setEnabled(editable)
            delete.setEnabled(editable or playlist.synclassic)  # smart playlists: neither
            if not editable:
                note = menu.addAction("Smart playlist (read-only)" if playlist.smart else "Synced by Synclassic")
                note.setEnabled(False)
            menu.addSeparator()
            export = menu.addAction("Export as .m3u8…")
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen == new:
            self.new_ipod_playlist([])
        elif chosen == imp:
            self.import_ipod_playlist()
        elif chosen == rename and playlist is not None:
            name, ok = QInputDialog.getText(self, "Rename Playlist", "New name:", text=playlist.name)
            if ok and name.strip() and name.strip() != playlist.name:
                self._ipod_edit("Renaming…", lambda ipod, backup: manage.rename_playlist(ipod, playlist.id, name.strip(), backup),
                                done_message=f"Renamed to “{name.strip()}”")
        elif chosen == delete and playlist is not None:
            self._delete_ipod_playlist(playlist)
        elif chosen == export and playlist is not None:
            target, _ = QFileDialog.getSaveFileName(self, "Export playlist", f"{playlist.name}.m3u8", "Playlists (*.m3u8)")
            if target:
                count = manage.export_m3u(self.ipod, playlist.id, pathlib.Path(target))
                self.status_label.setText(f"Exported {count} songs to {pathlib.Path(target).name}")

    def _delete_ipod_playlist(self, playlist) -> None:
        from synclassic.ipod import manage
        from synclassic.ipod import sync as ipod_sync

        library_playlist = None
        if playlist.synclassic and self.ipod is not None:
            # Is it still one of Synclassic's playlists? Then the next sync would bring it back.
            keys = {k for k, v in ipod_sync.load_state(self.ipod)["playlists"].items() if int(v["id"], 16) == playlist.id}
            library_playlist = next((p for p in self.library.playlists() if ipod_sync.playlist_key(p) in keys), None)
        if library_playlist is not None:
            question = (f"“{playlist.name}” is synced by Synclassic. Remove it from Synclassic and delete "
                        "it from your iPod? (Otherwise the next sync would put it back.) Its songs stay on your Mac; "
                        "songs only Synclassic needed for it are removed from the iPod at the next sync.")
        else:
            question = f"Delete the playlist “{playlist.name}” from your iPod? Its songs stay on the iPod."
        if QMessageBox.question(self, "Delete Playlist", question) != QMessageBox.StandardButton.Yes:
            return
        if library_playlist is not None:
            self.library.remove_playlist(library_playlist)
            finalize(self.library)
        self._ipod_edit(
            "Deleting playlist…",
            lambda ipod, backup: manage.delete_playlist(ipod, playlist.id, backup, synced_too=True),
            select=lambda _: ("ipod", "music"),
            done_message=f"Deleted “{playlist.name}”",
        )

    def _ipod_song_menu(self, table, position) -> None:
        from synclassic.ipod import manage

        ids = table.selected_ids()
        if not ids or self.ipod_contents is None:
            return
        menu = QMenu(self)
        info = menu.addAction("Get Info…")
        genius = menu.addAction("Make Genius Playlist")
        genius.setEnabled(len(ids) == 1)
        menu.addSeparator()
        add_menu = menu.addMenu("Add to Playlist")
        new_from = add_menu.addAction("New Playlist from Selection…")
        add_menu.addSeparator()
        targets = {}
        for playlist in self.ipod_contents.playlists:
            if self._editable_playlist(playlist):
                targets[add_menu.addAction(playlist.name)] = playlist
        current = self._current_ipod_playlist() if table is self.ipod_songs else None
        remove = top = bottom = None
        if current is not None and self._editable_playlist(current):
            menu.addSeparator()
            remove = menu.addAction("Remove from Playlist")
            if table.in_own_order():
                top = menu.addAction("Move to Top")
                bottom = menu.addAction("Move to Bottom")
        menu.addSeparator()
        delete = menu.addAction("Delete from iPod…")
        reveal = menu.addAction("Show in Finder")
        reveal.setEnabled(len(ids) == 1)
        chosen = menu.exec(table.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen == info:
            self.get_info(table)
        elif chosen == genius:
            song = self.ipod_contents.songs.get(ids[0])
            if song:
                self.make_genius(song.artist, song.title)
        elif chosen == new_from:
            self.new_ipod_playlist(ids)
        elif chosen in targets:
            self.add_to_ipod_playlist(targets[chosen], ids)
        elif chosen == remove:
            self._remove_from_playlist(current, ids)
        elif chosen in (top, bottom):
            rest = [i for i in current.song_ids if i not in set(ids)]
            order = (ids + rest) if chosen == top else (rest + ids)
            self._ipod_edit("Reordering…", lambda ipod, backup: manage.set_playlist_songs(ipod, current.id, order, backup))
        elif chosen == delete:
            self._delete_from_ipod(ids)
        elif chosen == reveal:
            song = self.ipod_contents.songs.get(ids[0])
            if song and self.ipod:
                reveal_in_finder(self.ipod.root / song.path)

    # --- playback ----------------------------------------------------------------------------------

    def _ipod_icon(self):
        if not hasattr(self, "_ipod_icon_cache"):
            from PySide6.QtCore import QRectF
            from PySide6.QtGui import QIcon, QPainter, QPixmap

            from synclassic.gui.widgets import draw_source_icon

            pixmap = QPixmap(32, 32)
            pixmap.setDevicePixelRatio(2)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_source_icon(painter, QRectF(0, 0, 16, 16), "ipod")
            painter.end()
            self._ipod_icon_cache = QIcon(pixmap)
        return self._ipod_icon_cache

    def _speaker_icon(self):
        from PySide6.QtGui import QIcon

        from synclassic.gui.widgets import speaker_icon

        if not hasattr(self, "_speaker_cache"):
            self._speaker_cache = speaker_icon()
        return self._speaker_cache

    def play_pause(self) -> None:
        if self.player.current is not None:
            self.player.toggle()
            return
        # Nothing loaded yet: play the selected song (or the list from the top).
        table = self._focused_ipod_table() if self.stack.currentIndex() in (3, 4, 5, 6) else None
        if table is not None:
            rows = sorted(i.row() for i in table.selectionModel().selectedRows())
            self._play_from_table(table, rows[0] if rows else 0)
        elif self.stack.currentIndex() == 0:
            self._library_double_clicked(start_at_selection=True)

    def _library_items(self) -> list[tuple[PlayItem, int]]:
        """The library list's playable songs, as (item, row)."""
        items = []
        for row in range(self.table.topLevelItemCount()):
            tree_item = self.table.topLevelItem(row)
            if tree_item.isHidden():
                continue
            track = self.library.track(tree_item.data(0, Qt.ItemDataRole.UserRole))
            if track is None or not track.has_file:
                continue
            t = track.track
            items.append((PlayItem(pathlib.Path(track.file_path), t.title, t.artist, t.album, t.album_artist,
                                   t.duration_ms or 0, ("lib", track.id)), row))
        return items

    def _library_double_clicked(self, start_at_selection: bool = False) -> None:
        current = self.table.currentItem()
        if current is None and not start_at_selection:
            return
        track = self.library.track(current.data(0, Qt.ItemDataRole.UserRole)) if current else None
        if self.current_key == ATTENTION or (track is not None and not track.has_file):
            self.pick_selected()  # nothing to play: choose a version instead
            return
        items = self._library_items()
        if not items:
            return
        rows = [row for _, row in items]
        start = rows.index(self.table.indexOfTopLevelItem(current)) if current and self.table.indexOfTopLevelItem(current) in rows else 0
        self.player.play_list([item for item, _ in items], start)

    def _play_from_table(self, table, row: int) -> None:
        self._play_ipod_songs(table.song_ids_in_view(), row)

    def _play_ipod_songs(self, ids: list, row: int) -> None:
        contents, ipod = self.ipod_contents, self.ipod
        if contents is None or ipod is None:
            return
        items, start = [], 0
        for n, song_id in enumerate(ids):
            song = contents.songs.get(song_id)
            if song is None or not song.path:
                continue
            if n == row:
                start = len(items)
            items.append(PlayItem(ipod.root / song.path, song.title, song.artist, song.album, song.album_artist,
                                  song.length_ms, ("ipod", song.id), contents.covers.get(song.dbid),
                                  podcast=song.kind == "podcast"))
        self.player.play_list(items, start)

    def _set_shuffle(self, on: bool) -> None:
        self.player.set_shuffle(on)
        self.shuffle_button.setChecked(on)

    def _cycle_repeat(self) -> None:
        mode = self.player.cycle_repeat()
        label = {"off": "Repeat: Off", "all": "Repeat: All", "one": "Repeat: One"}[mode]
        self.repeat_action.setText(label)
        self.repeat_button.setChecked(mode != "off")
        from PySide6.QtGui import QIcon

        from synclassic.gui.widgets import control_pixmap

        self._repeat_icon = "repeat_one" if mode == "one" else "repeat"
        self.repeat_button.setIcon(QIcon(control_pixmap(self._repeat_icon, color=theme.c("icon"))))
        self.repeat_button.setToolTip(label)

    def _playing_changed(self, playing: bool) -> None:
        self.now_playing.set_playing(playing)
        self.play_button.symbol = "pause" if playing else "play"
        self.play_button.update()
        self.play_action.setText("Pause" if playing else "Play")

    def _track_changed(self, item) -> None:
        self.now_playing.set_position(0)
        self._load_now_playing(item)
        self._playing_key = item.key if item is not None else None
        song_id = item.key[1] if item is not None and item.key and item.key[0] == "ipod" else None
        for table in self._ipod_tables():
            table.source.set_playing(song_id)
        for row in range(self.table.topLevelItemCount()):
            tree_item = self.table.topLevelItem(row)
            playing = self._playing_key == ("lib", tree_item.data(0, Qt.ItemDataRole.UserRole))
            from PySide6.QtGui import QIcon

            tree_item.setIcon(0, self._speaker_icon() if playing else QIcon())
        if item is None:
            self.lcd.hide_now_playing()
            self.artwork.hide()
            self.artwork_title.hide()
            self._playing_changed(False)
            if self.job is None:
                self.status_label.setText("Synclassic")
                self._idle_lcd()
            return
        if self.job is None:
            self.lcd.show_now_playing(item.title, item.line)
        self._load_artwork(item)

    def _position_changed(self, position: int, duration: int) -> None:
        self.now_playing.set_position(position)
        if self.job is None:
            if not self.lcd.seek_row.isVisible() and self.player.current is not None:
                self._idle_lcd()
            self.lcd.set_times(position, duration)

    def _load_artwork(self, item) -> None:
        from PySide6.QtGui import QImage, QPixmap

        from synclassic.ipod import artwork as art
        from synclassic.ipod import browse

        ipod = self.ipod

        def work(task):
            data = art.embedded_cover(item.path)
            if data:
                image = QImage.fromData(data)
                if not image.isNull():
                    return image
            if item.cover_file is not None and item.cover_file.is_file():
                image = QImage(str(item.cover_file))
                if not image.isNull():
                    return image
            if item.cover and ipod is not None:
                picture = browse.cover(ipod, item.cover)
                if picture is not None:
                    raw = picture.tobytes()
                    return QImage(raw, picture.width, picture.height, picture.width * 3, QImage.Format.Format_RGB888).copy()
            return None

        def show(image):
            if self.player.current is not item:
                return
            self.artwork_title.show()
            self.artwork.show()
            width = max(120, self.sidebar.width())
            if image is None:
                from synclassic.gui.ipod_views import placeholder_cover

                pixmap = placeholder_cover(width)
            else:
                pixmap = QPixmap.fromImage(image).scaled(width, width, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation)
            self.artwork.setFixedHeight(pixmap.height())
            self.artwork.setPixmap(pixmap)

        run_in_background(self, work, show, lambda error: None)

    def _update_scrobble_count(self) -> None:
        from synclassic import scrobble

        try:
            count = scrobble.waiting()
        except OSError:
            count = 0
        self.scrobble_button.setText(f"Scrobble Now ({count})" if count else "Scrobble Now")
        self.scrobble_action.setText(f"Scrobble to Last.fm ({count} waiting)" if count else "Scrobble to Last.fm")

    def scrobble_now(self, quiet: bool = False) -> None:
        """Send waiting plays to Last.fm. quiet=True (after a sync): no dialogs, LCD message only."""
        from synclassic import lastfm, scrobble

        if self.job is not None:
            return
        if not lastfm.connected_user():
            if not quiet:
                QMessageBox.information(self, "Last.fm", "Connect your Last.fm account in Settings first.")
            return
        if scrobble.waiting() == 0:
            if not quiet:
                self.status_label.setText("No plays to scrobble. Plays are picked up at each sync or change.")
            return

        def done(result):
            message = result.describe()
            self.say(message + "".join(f"\n    {n} × {reason}" for reason, n in (result.reasons or {}).items()))
            QTimer.singleShot(0, lambda: (self.status_label.setText(message), self._update_scrobble_count()))

        self._run_job("Scrobbling to Last.fm…", lambda task: scrobble.submit(), done, verb="Scrobbling")

    def _send_otg_to_spotify(self) -> None:
        """Make the iPod's On-The-Go playlists on Spotify (in the background; they wait if it fails)."""
        from synclassic import otg_spotify

        try:
            if not otg_spotify.waiting():
                return
        except OSError:
            return

        def failed(error):
            self.say(f"Spotify: {error} (the On-The-Go playlists wait for next time)")

        run_in_background(self, lambda task: otg_spotify.send(), lambda result: self.say(result.describe()), failed)

    def theme_changed(self) -> None:
        """The appearance changed (or was first set): redraw the icons that are pictures."""
        from PySide6.QtGui import QIcon

        from synclassic.gui.widgets import control_pixmap

        colour = theme.c("icon")
        quiet, loud = self._speakers
        quiet.setPixmap(speaker_pixmap(0, 12, colour))
        loud.setPixmap(speaker_pixmap(2, 12, colour))
        self.shuffle_button.setIcon(QIcon(control_pixmap("shuffle", color=colour)))
        self.karaoke_button.setIcon(QIcon(control_pixmap("lyrics", color=colour)))
        self.visualizer_button.setIcon(QIcon(control_pixmap("visualizer", color=colour)))
        self.repeat_button.setIcon(QIcon(control_pixmap(getattr(self, "_repeat_icon", "repeat"), color=colour)))
        if self.ipod is not None:
            self._show_ipod_choices()

    def _focused_ipod_table(self):
        focus = QApplication.focusWidget()
        for table in self._ipod_tables():
            if focus is table:
                return table
        index = self.stack.currentIndex()
        return {3: self.ipod_songs, 4: self.albums_page.songs, 5: self.artists_page.songs,
                6: self.genres_page.songs}.get(index)

    def get_info(self, table=None) -> None:
        from synclassic.gui.maintenance_dialogs import InfoDialog
        from synclassic.ipod import manage

        table = table if table is not None and not isinstance(table, bool) else self._focused_ipod_table()
        if table is None and self.stack.currentWidget() is self.table:  # Synclassic's own songs
            self.library_get_info()
            return
        if table is None or self.ipod_contents is None:
            return
        songs = [self.ipod_contents.songs[i] for i in table.selected_ids() if i in self.ipod_contents.songs]
        if not songs:
            return
        dialog = InfoDialog(songs, self)
        if dialog.exec() != InfoDialog.DialogCode.Accepted:
            return
        changes = dialog.changes()
        if not changes:
            return
        ids = [s.id for s in songs]
        self._ipod_edit(
            "Saving song info…",
            lambda ipod, backup: manage.edit_songs(ipod, ids, changes, backup),
            done_message=f"Updated {len(ids)} song{'s' if len(ids) != 1 else ''}",
        )

    def show_backups(self) -> None:
        from synclassic.gui.maintenance_dialogs import BackupsDialog

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        BackupsDialog(self, self.ipod).exec()

    def show_cleanup(self) -> None:
        from synclassic.gui.maintenance_dialogs import CleanupDialog

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        CleanupDialog(self, self.ipod).exec()

    def fix_squeaky_songs(self) -> None:
        """Re-encode songs already on the iPod whose AAC wasn't made by Apple's encoder (they squeak)."""
        from synclassic.ipod import reencode

        ipod = self.ipod
        if ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        answer = QMessageBox.question(
            self, "Fix Squeaky Songs",
            "If songs on your iPod squeak now and then, this re-encodes them with Apple's own encoder, which "
            "plays clean. Play counts, ratings and playlists stay, and the iPod is backed up first. You can stop "
            "any time.\n\nA song whose file is damaged gets a fresh copy from YouTube Music instead.\n\n"
            "Fix them now?")
        if answer != QMessageBox.StandardButton.Yes:
            return

        def work(task):
            corrected = ""
            stale = reencode.stale_sizes(ipod)
            if stale:
                task.say(f"{len(stale)} re-encoded songs stop early (the iPod's database still has their old size); "
                         "correcting that…")
                reencode.repair_sizes(ipod, stale, say=task.say)
                corrected = f"Corrected {len(stale)} songs that stopped early. "
            task.say("Looking for songs that weren't made by Apple's encoder…")
            songs = reencode.find(ipod, progress=lambda n, total: task.progress.emit(n, total, "Checking songs"))
            if not songs:
                return {"summary": corrected + "No squeaky songs: every song on the iPod is already fine."}
            task.say(f"{len(songs)} songs to fix.")
            result = reencode.fix(ipod, songs, say=task.say, should_stop=task.should_stop,
                                  progress=task.progress.emit, fresh=reencode.download_fresh)
            summary = corrected + f"Fixed {len(result.fixed)} songs."
            if result.replaced:
                summary += f" Replaced {len(result.replaced)} damaged songs with fresh copies."
            if result.failed:
                summary += f" {len(result.failed)} couldn't be fixed (see the activity log)."
            return {"summary": summary}

        def finished(result):
            self._backed_up.add(ipod.root)
            self._load_ipod_contents()

        self._run_job("Fixing squeaky songs…", work, finished, verb="Fixing")

    def soundcheck_other_songs(self) -> None:
        from synclassic.ipod import soundcheck

        ipod = self.ipod
        if ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        count = len(soundcheck.missing(ipod))
        if not count:
            QMessageBox.information(self, "Sound Check", "Every song on the iPod already has Sound Check.")
            return
        minutes = max(1, round(count * 0.5 / 60))
        answer = QMessageBox.question(
            self, "Sound Check",
            f"Measure the loudness of {count} songs so they all play at the same volume? About {minutes} min.\n\n"
            "Then turn it on on the iPod: Settings → Sound Check.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        make_backup = ipod.root not in self._backed_up

        def work(task):
            done = soundcheck.apply(ipod, make_backup, task.say, task.progress.emit, task.should_stop)
            return {"summary": f"Sound Check set for {done} songs."}

        def finished(result):
            self._backed_up.add(ipod.root)
            self._load_ipod_contents()

        self._run_job("Measuring loudness…", work, finished, verb="Measuring")

    def get_lyrics(self) -> None:
        from synclassic.ipod import lyrics_sync

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        ipod, path = self.ipod, self.library_path
        mac = len(lyrics_sync.library_missing(self.library))
        on_ipod = len(lyrics_sync.ipod_missing(ipod, self.library)) if ipod is not None else 0
        if not mac and not on_ipod:
            QMessageBox.information(self, "Lyrics", "Every song already has lyrics (or none were found recently).")
            return
        where = [f"{mac} songs on this Mac"] if mac else []
        if on_ipod:
            where.append(f"{on_ipod} songs on the iPod")
        answer = QMessageBox.question(
            self, "Get Lyrics",
            f"Look up lyrics for {' and '.join(where)} on lrclib.net and put them inside the songs?\n\n"
            "On the iPod, play a song and press the center button to see them. You can stop any time.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        make_backup = ipod is not None and ipod.root not in self._backed_up

        def work(task):
            library = Library(path)
            try:
                parts = []
                if mac:
                    result = lyrics_sync.fill_library(library, progress=task.progress.emit,
                                                      should_stop=task.should_stop, say=task.say)
                    parts.append(f"Mac: {result.summary()}")
                if on_ipod and not task.should_stop():
                    result = lyrics_sync.fill_ipod(ipod, library, make_backup=make_backup, progress=task.progress.emit,
                                                   should_stop=task.should_stop, say=task.say)
                    parts.append(f"iPod: {result.summary()}")
                for part in parts:
                    task.say(part)
                return {"summary": " ".join(parts)}
            finally:
                library.close()

        def finished(result):
            if ipod is not None:
                self._backed_up.add(ipod.root)
                self._load_ipod_contents()

        self._run_job("Getting lyrics…", work, finished, verb="Lyrics for")

    def fill_in_info(self) -> None:
        from synclassic.ipod import info_fill

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        ipod, path = self.ipod, self.library_path
        mac = len(info_fill.library_missing(self.library))
        on_ipod = len(info_fill.ipod_missing(ipod, self.library)) if ipod is not None else 0
        if not mac and not on_ipod:
            QMessageBox.information(self, "Genres & Years", "Every song already has a genre and year "
                                    "(or nothing was found for it recently).")
            return
        where = [f"{mac} songs on this Mac"] if mac else []
        if on_ipod:
            where.append(f"{on_ipod} songs on the iPod")
        answer = QMessageBox.question(
            self, "Fill In Genres & Years",
            f"Look up the missing genre and year of {' and '.join(where)} (Apple Music, then MusicBrainz)? "
            "Nothing that's already filled in is changed. You can stop any time.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        make_backup = ipod is not None and ipod.root not in self._backed_up

        def work(task):
            library = Library(path)
            try:
                parts = []
                if mac:
                    result = info_fill.fill_library(library, progress=task.progress.emit,
                                                    should_stop=task.should_stop, say=task.say)
                    parts.append(f"Mac: {result.summary()}")
                if on_ipod and not task.should_stop():
                    result = info_fill.fill_ipod(ipod, library, make_backup=make_backup, progress=task.progress.emit,
                                                 should_stop=task.should_stop, say=task.say)
                    parts.append(f"iPod: {result.summary()}")
                for part in parts:
                    task.say(part)
                return {"summary": " ".join(parts)}
            finally:
                library.close()

        def finished(result):
            if ipod is not None:
                self._backed_up.add(ipod.root)
                self._load_ipod_contents()

        self._run_job("Filling in genres and years…", work, finished, verb="Looking up")

    def tidy_ipod(self) -> None:
        """One pass over the iPod (and this Mac's songs): check the iPod and fill in what's missing —
        lyrics, genre and year, and sharp album art — then say what was done and what still needs you."""
        from synclassic.ipod import art_fix, info_fill, lyrics_sync

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        ipod, path = self.ipod, self.library_path
        mac_lyrics, mac_info = len(lyrics_sync.library_missing(self.library)), len(info_fill.library_missing(self.library))
        ipod_lyrics = len(lyrics_sync.ipod_missing(ipod, self.library)) if ipod is not None else 0
        ipod_info = len(info_fill.ipod_missing(ipod, self.library)) if ipod is not None else 0
        attention = [i for i in self.library.tracks_in_playlists() if i.status in ATTENTION_STATUSES]
        what = []
        if ipod is not None:
            what.append("Check the iPod for problems")
        if mac_lyrics or ipod_lyrics:
            what.append(f"Add lyrics to {mac_lyrics + ipod_lyrics} songs")
        if mac_info or ipod_info:
            what.append(f"Fill in genre and year for {mac_info + ipod_info} songs")
        what.append("Find and put on missing or blurry album art")
        if attention:
            what.append(f"Point out the {len(attention)} song{'s' if len(attention) != 1 else ''} that need attention")
        where = f"“{ipod.name}”" if ipod is not None else "the songs on this Mac"
        answer = QMessageBox.question(
            self, "Tidy My iPod" if ipod is not None else "Tidy My Music",
            f"Tidy up {where}?\n\n• " + "\n• ".join(what) + "\n\nNothing already filled in is changed, and a backup "
            "is made before anything on the iPod changes. You can stop any time.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        make_backup = ipod is not None and ipod.root not in self._backed_up

        def work(task):
            from synclassic.ipod.check import check

            library = Library(path)
            done: list[str] = []
            backed_up = not make_backup
            try:
                if not task.should_stop() and (mac_lyrics or ipod_lyrics):
                    if mac_lyrics:
                        result = lyrics_sync.fill_library(library, progress=task.progress.emit,
                                                          should_stop=task.should_stop, say=task.say)
                        done.append(f"Lyrics on this Mac: {result.summary()}")
                    if ipod_lyrics and ipod is not None and not task.should_stop():
                        result = lyrics_sync.fill_ipod(ipod, library, make_backup=not backed_up,
                                                       progress=task.progress.emit, should_stop=task.should_stop,
                                                       say=task.say)
                        done.append(f"Lyrics on the iPod: {result.summary()}")
                        backed_up = backed_up or bool(result.found)
                if not task.should_stop() and (mac_info or ipod_info):
                    if mac_info:
                        result = info_fill.fill_library(library, progress=task.progress.emit,
                                                        should_stop=task.should_stop, say=task.say)
                        done.append(f"Genres and years on this Mac: {result.summary()}")
                    if ipod_info and ipod is not None and not task.should_stop():
                        result = info_fill.fill_ipod(ipod, library, make_backup=not backed_up,
                                                     progress=task.progress.emit, should_stop=task.should_stop,
                                                     say=task.say)
                        done.append(f"Genres and years on the iPod: {result.summary()}")
                        backed_up = backed_up or bool(result.updated)

                if not task.should_stop():
                    def scanning(number, total, text):
                        task.progress.emit(number, total, f"Checking covers… {number} of {total} albums")

                    albums = art_fix.scan(ipod, library, False, scanning, task.should_stop) if ipod else []
                    on_ipod = {p for album in albums for p in album.library_files}
                    albums += art_fix.scan_library(library, on_ipod, scanning, task.should_stop)

                    def finding(number, total, text):
                        task.progress.emit(number, total, f"Looking for sharp covers… {number} of {total}: {text}")

                    if albums:
                        art_fix.find_covers(albums, progress=finding, should_stop=task.should_stop)
                    covers = [album for album in albums if album.new_cover]
                    if covers and not task.should_stop():
                        target = ipod if ipod is not None and any(album.songs for album in covers) else None
                        count = art_fix.apply(target, covers, make_backup=not backed_up, say=task.say)
                        done.append(f"Album art: new covers for {count} song{'s' if count != 1 else ''} "
                                    f"({len(covers)} album{'s' if len(covers) != 1 else ''}).")
                    elif not albums:
                        done.append("Album art: every album already has a sharp cover.")
                    else:
                        done.append(f"Album art: {len(albums)} album{'s' if len(albums) != 1 else ''} could look "
                                    "better, but no sharper cover was found.")
                if ipod is not None and not task.should_stop():
                    report = check(ipod)
                    done.append("iPod check: looks good." if report.safe_to_manage
                                else "iPod check found: " + "; ".join(report.problems))
                if attention:
                    done.append(f"Still need attention: {len(attention)} song{'s' if len(attention) != 1 else ''} "
                                "(see Needs Attention).")
                for line in done:
                    task.say(line)
                return {"summary": "Stopped." if task.should_stop() else "Tidy finished.", "details": done}
            finally:
                library.close()

        def finished(result):
            if ipod is not None:
                self._backed_up.add(ipod.root)
                self._load_ipod_contents()
            if isinstance(result, dict):
                box = QMessageBox(self)
                box.setWindowTitle("Tidy My iPod" if ipod is not None else "Tidy My Music")
                box.setIcon(QMessageBox.Icon.Information)
                box.setText(result.get("summary", "Done."))
                box.setInformativeText("\n".join(result.get("details", [])))
                box.exec()

        self._run_job("Tidying up…", work, finished, verb="Tidying")

    def _rockbox_toggled(self, on: bool) -> None:
        from synclassic.ipod import rockbox

        if self.ipod is not None:
            rockbox.set_mode(self.ipod, rockbox.ROCKBOX if on else rockbox.APPLE)
            self.say(f"{self.ipod.name} is synced for {'Rockbox' if on else 'Apple firmware'} from now on.")

    def show_extras(self) -> None:
        from synclassic.gui.maintenance_dialogs import ExtrasDialog

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        ExtrasDialog(self.ipod, self).exec()

    def add_audiobooks(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        from synclassic.ipod import manage

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add Audiobooks to the iPod", str(pathlib.Path.home()),
            "Audiobooks (" + " ".join(f"*{ext}" for ext in manage.AUDIOBOOK_TYPES) + ")")
        if not files:
            return
        paths = [pathlib.Path(f) for f in files]
        self._ipod_edit("Copying audiobooks…", lambda ipod, backup: manage.add_audiobooks(ipod, paths, backup),
                        select=lambda n: ("ipod", "audiobooks"),
                        done_message=lambda n: f"Added {n} audiobook{'s' if n != 1 else ''}")

    def choose_smart_playlists(self) -> None:
        from synclassic.gui.maintenance_dialogs import SmartPlaylistsDialog
        from synclassic.ipod import smart
        from synclassic.ipod.sync import load_state

        ipod = self.ipod
        if ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        current = set(smart.chosen(load_state(ipod)))
        dialog = SmartPlaylistsDialog(current, self)
        if not dialog.exec() or dialog.chosen() == current:
            return
        wanted = dialog.chosen()
        self._ipod_edit("Updating smart playlists…",
                        lambda ipod, backup: smart.set_smart_playlists(ipod, wanted, backup),
                        done_message=lambda changes: "Smart playlists: " + (", ".join(changes) or "up to date"))

    def show_fix_art(self) -> None:
        from synclassic.gui.art_dialog import ArtFixDialog

        ArtFixDialog(self, self.ipod, self.library_path).exec()  # without an iPod: songs on this Mac

    def restore_ipod_backup(self, folder) -> None:
        from synclassic.ipod import manage

        ipod = self.ipod
        if ipod is None or self.job is not None:
            return

        def done(result):
            self._backed_up.add(ipod.root)
            QTimer.singleShot(0, lambda: self.status_label.setText("Backup restored"))
            self._load_ipod_contents()
            if self.current_key == IPOD:
                self._show_ipod()

        self._run_job("Restoring backup…", lambda task: manage.restore_backup(ipod, folder), done, verb="Restoring")

    def _remove_from_playlist(self, playlist, ids) -> None:
        from synclassic.ipod import manage

        remaining = [i for i in playlist.song_ids if i not in set(ids)]
        self._ipod_edit(
            "Removing from playlist…",
            lambda ipod, backup: manage.set_playlist_songs(ipod, playlist.id, remaining, backup),
            done_message=f"Removed {len(ids)} song{'s' if len(ids) != 1 else ''} from “{playlist.name}”",
        )

    def _delete_pressed(self, table) -> None:
        ids = table.selected_ids()
        if not ids:
            return
        current = self._current_ipod_playlist() if table is self.ipod_songs else None
        if current is not None:
            if self._editable_playlist(current):
                self._remove_from_playlist(current, ids)
            else:
                QMessageBox.information(self, "Can't change this playlist", self._why_not_editable(current))
        else:
            self._delete_from_ipod(ids)

    def _delete_from_ipod(self, ids) -> None:
        from synclassic.ipod import manage

        songs = [self.ipod_contents.songs[i] for i in ids if i in self.ipod_contents.songs]
        names = "\n".join(f"• {s.artist} – {s.title}" if s.artist else f"• {s.title}" for s in songs[:8])
        more = f"\n…and {len(songs) - 8} more" if len(songs) > 8 else ""
        answer = QMessageBox.question(
            self, "Delete from iPod",
            f"Delete {len(songs)} song{'s' if len(songs) != 1 else ''} from your iPod? They're removed from every "
            f"playlist and their files are deleted.\n\n{names}{more}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._ipod_edit(
            "Deleting from iPod…",
            lambda ipod, backup: manage.delete_songs(ipod, set(ids), backup),
            done_message=lambda count: f"Deleted {count} song{'s' if count != 1 else ''} from your iPod",
        )

    def _reorder(self, ids, row) -> None:
        from synclassic.ipod import manage

        playlist = self._current_ipod_playlist()
        if playlist is None or playlist.smart:
            return
        shown = self.ipod_songs.song_ids_in_view()
        moving = set(ids)
        before = [i for i in shown[:row] if i not in moving]
        after = [i for i in shown[row:] if i not in moving]
        order = before + [i for i in shown if i in moving] + after
        if order == playlist.song_ids:
            return
        if self._editable_playlist(playlist):
            self._ipod_edit("Reordering…", lambda ipod, backup: manage.set_playlist_songs(ipod, playlist.id, order, backup))
            return
        # A playlist Synclassic syncs: you choose whether the library keeps the new order (then the
        # next sync keeps it too) or it's only on the iPod until the next sync.
        from synclassic.ipod import sync

        path = self.library_path
        keep = True
        linked = sync.library_playlist_for(self.library, self.ipod, playlist.id) if self.ipod is not None else None
        if linked is not None:
            box = QMessageBox(QMessageBox.Icon.Question, "Change the Order",
                              f"“{linked.name}” is synced by Synclassic. Keep this order from now on?", parent=self)
            box.setInformativeText("Keep My Order: the next sync keeps it.\n"
                                   "Just on the iPod: the next sync puts the old order back.")
            keep_button = box.addButton("Keep My Order", QMessageBox.ButtonRole.AcceptRole)
            once_button = box.addButton("Just on the iPod", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(keep_button)
            box.exec()
            if box.clickedButton() not in (keep_button, once_button):
                self._load_ipod_contents()  # put the list back as it is on the iPod
                return
            keep = box.clickedButton() is keep_button

        def reorder(ipod, backup):
            library = Library(path)
            try:
                kept = sync.reorder_synced_playlist(library, ipod, playlist.id, order, backup, keep=keep)
                return kept.name if kept is not None else None
            finally:
                library.close()

        def done(name):
            if name is not None:
                return f"Reordered “{name}” on the iPod and in your library (the next sync keeps your order)."
            if linked is not None:
                return f"Reordered “{playlist.name}” on the iPod (the next sync puts back the playlist's order)."
            return (f"Reordered “{playlist.name}” on the iPod. It's no longer in Synclassic, so the next full sync "
                    "removes it from the iPod.")

        self._ipod_edit("Reordering…", reorder, done_message=done)

    def _load_ipod_contents(self) -> None:
        """Read what's on the iPod (in the background), then show it in the source list."""
        ipod = self.ipod
        if ipod is None or not ipod.database_path.is_file():  # none, or Rockbox only (no Apple database)
            self.ipod_contents = None
            self.on_ipod_keys = set()
            self.ipod_graphic.set_contents(None)
            return
        from synclassic.ipod import browse

        path = self.library_path

        def read(task):
            from synclassic.ipod.sync import library_keys_on_ipod

            contents = browse.read(ipod)
            library = Library(path)
            try:
                keys = library_keys_on_ipod(library, ipod)
            except Exception:
                keys = set()
            finally:
                library.close()
            return contents, keys

        def done(result):
            contents, keys = result
            if self.ipod is not ipod:
                return
            self.ipod_contents = contents
            self.on_ipod_keys = keys
            self.ipod_graphic.set_contents(contents)
            self.albums_page.set_contents(contents)
            self.artists_page.set_contents(contents)
            self.genres_page.set_contents(contents)
            self.refresh()
            self._load_covers(ipod, contents)

        run_in_background(self, read, done, lambda error: self.say(f"Couldn't read the iPod's music: {error}"))

    def _load_covers(self, ipod, contents) -> None:
        from PySide6.QtGui import QImage

        from synclassic.ipod import browse

        albums = self.albums_page.grid.albums

        def work(task):
            images = []
            for row, album in enumerate(albums):
                location = contents.covers.get(album.cover_dbid) if album.cover_dbid else None
                if not location:
                    continue
                try:
                    picture = browse.cover(ipod, location)
                except OSError:
                    continue
                if picture is not None:
                    data = picture.tobytes()
                    image = QImage(data, picture.width, picture.height, picture.width * 3, QImage.Format.Format_RGB888).copy()
                    images.append((row, image))
            return images

        def done(images):
            if self.ipod_contents is not contents:
                return
            for row, image in images:
                self.albums_page.set_cover(row, image)

        run_in_background(self, work, done, lambda error: None)

    def _apply_search(self) -> None:
        text = self.search.text()
        index = self.stack.currentIndex()
        if index == 3:
            self.ipod_songs.proxy.set_query(text)
        elif index == 4:
            self.albums_page.filter(text)
            self.albums_page.songs.proxy.set_query(text)
        elif index in (5, 6):
            (self.artists_page if index == 5 else self.genres_page).filter(text)
        elif index == 7:
            self.podcasts_page.apply_search(text)
        words = self.search.text().casefold().split()
        for i in range(self.table.topLevelItemCount()):
            row = self.table.topLevelItem(i)
            haystack = " ".join(row.text(c) for c in (1, 2, 3)).casefold()
            row.setHidden(bool(words) and not all(w in haystack for w in words))

    # --- podcasts --------------------------------------------------------------------------------

    def _podcasts(self):
        from synclassic.podcasts.store import Podcasts

        return Podcasts(self.library)

    def _show_podcast_buttons(self, on: bool) -> None:
        self.subscribe_button.setVisible(on)
        self.podcasts_button.setVisible(on)

    def _podcast_cover(self, store, podcast):
        from PySide6.QtGui import QPixmap

        path = store.cover_path(podcast, load_settings().music_path)
        try:
            stamp = path.stat().st_mtime
        except OSError:
            return None
        cached = self._cover_cache.get(podcast.id)
        if cached and cached[0] == stamp:
            return cached[1]
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return None
        pixmap = pixmap.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(2)
        self._cover_cache[podcast.id] = (stamp, pixmap)
        return pixmap

    def _show_podcasts(self) -> None:
        store = self._podcasts()
        shows, covers = [], {}
        for podcast in store.podcasts():
            episodes = store.episodes(podcast.id)
            shows.append((podcast, episodes, {e.id for e in store.wanted(podcast)}))
            cover = self._podcast_cover(store, podcast)
            if cover is not None:
                covers[podcast.id] = cover
        self.header_strip.show()
        self.note.hide()
        self.update_one.hide()
        self._show_podcast_buttons(True)
        self.podcasts_button.setEnabled(self.job is None)
        self.title.setText("Podcasts")
        if shows:
            new = store.new_count()
            self.subtitle.setText(
                f"{len(shows)} podcast{'s' if len(shows) != 1 else ''} · {new} new episode{'s' if new != 1 else ''} · "
                "the newest unplayed episodes of each go on your iPod when you sync")
        else:
            self.subtitle.setText("No podcasts yet. Press Subscribe… to find one.")
        self.podcasts_page.fill(shows, covers, self._downloading_episodes)
        self.stack.setCurrentIndex(7)
        self._apply_search()

    def subscribe_podcast(self) -> None:
        from synclassic.gui.podcast_dialog import SubscribeDialog

        dialog = SubscribeDialog(self)
        if not dialog.exec() or not dialog.feed_urls:
            return
        urls = dialog.feed_urls
        path = self.library_path
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current update to finish, or press Stop.")
            return

        def work(task: Task):
            from synclassic.podcasts.store import Podcasts

            library = Library(path)
            try:
                store = Podcasts(library)
                titles = []
                for url in urls:
                    task.progress.emit(0, 0, "Reading the podcast…")
                    try:
                        podcast = store.subscribe(url)
                    except Exception as error:  # a bad feed shouldn't stop the others
                        task.say(f"Couldn't subscribe to {url}: {error}")
                        continue
                    titles.append(podcast.title)
                    task.say(f"Subscribed to {podcast.title}")
                    task.changed.emit()
                if titles:
                    _update_podcasts(library, task)
                return {"summary": f"Subscribed to {', '.join(titles)}." if titles else "Couldn't subscribe."}
            finally:
                library.close()

        self.current_key = PODCASTS
        self._run_job("Subscribing…", work)

    def update_podcasts(self, podcast_ids: list[int] | None = None) -> None:
        if self.job is not None:
            return
        if not isinstance(podcast_ids, list):  # e.g. a button's "checked" flag
            podcast_ids = None
        path = self.library_path

        def work(task: Task):
            library = Library(path)
            try:
                return {"summary": _update_podcasts(library, task, podcast_ids)}
            finally:
                library.close()

        self._run_job("Checking podcasts…", work)

    def download_episodes(self, episode_ids: list[int]) -> None:
        if self.job is not None or not episode_ids:
            return
        path = self.library_path
        music = load_settings().music_path
        self._downloading_episodes = set(episode_ids)

        def work(task: Task):
            from synclassic.podcasts.feed import FeedError
            from synclassic.podcasts.store import Podcasts

            library = Library(path)
            try:
                store = Podcasts(library)
                done = 0
                for number, episode_id in enumerate(episode_ids, start=1):
                    episode = store.episode(episode_id)
                    if task.should_stop():
                        break
                    if episode is None or episode.downloaded:
                        continue
                    task.progress.emit(number, len(episode_ids), episode.title)
                    try:
                        store.download(episode, music, should_stop=task.should_stop)
                        done += 1
                    except FeedError as error:
                        task.say(f"{episode.title}: {error}")
                    task.changed.emit()
                return {"summary": f"Downloaded {done} episode{'s' if done != 1 else ''}."}
            finally:
                library.close()

        def finished(result):
            self._downloading_episodes = set()

        self._run_job("Downloading episodes…", work, finished)

    def _episode_item(self, store, episode) -> PlayItem | None:
        podcast = store.podcast(episode.podcast_id)
        if podcast is None or not episode.downloaded:
            return None
        path = pathlib.Path(episode.file_path)
        return PlayItem(path, episode.title, podcast.author or podcast.title, podcast.title, podcast.author,
                        episode.duration_s * 1000, ("pod", episode.id), podcast=True,
                        cover_file=path.parent / "cover.jpg")

    def _play_episode(self, episode_id: int) -> None:
        store = self._podcasts()
        episode = store.episode(episode_id)
        if episode is None:
            return
        if not episode.downloaded:
            self.download_episodes([episode_id])
            return
        items = []
        start = 0
        for other_id in self.podcasts_page.episode_ids_in_view(episode.podcast_id):
            other = store.episode(other_id)
            item = self._episode_item(store, other) if other is not None else None
            if item is None:
                continue
            if other_id == episode_id:
                start = len(items)
            items.append(item)
        self.player.play_list(items, start)

    # --- menu bar, mini player, Last.fm while playing here ------------------------------------------

    def _apply_menu_bar_player(self) -> None:
        from synclassic.gui.mini_player import MenuBarPlayer

        wanted = load_settings().menu_bar_player
        if wanted and self.menu_bar_player is None:
            self.menu_bar_player = MenuBarPlayer(self)
            self.menu_bar_player.update(self.player.current)
            self.menu_bar_player.show()
        elif not wanted and self.menu_bar_player is not None:
            self.menu_bar_player.hide()
            self.menu_bar_player = None

    # --- Find Music -------------------------------------------------------------------------------

    def _in_library(self, song) -> bool:
        from synclassic.library import track_key
        from synclassic.sources.store import to_track

        item = self.library.db.execute("SELECT status FROM tracks WHERE key = ?", (track_key(to_track(song)),)).fetchone()
        return item is not None and item["status"] in ("downloaded", "review", "local")

    def _download_collection(self, playlist, what: str) -> None:
        finalize(self.library)
        self.refresh()
        if self.job is None:
            self.say(f"Getting {what}…")
            self.start_update([playlist.id], refresh_sources=False)
        else:
            self.say(f"{what} added; it downloads with the next update.")

    def get_store_song(self, song) -> None:
        from synclassic.sources import store

        playlist = store.get_song(self.library, song)
        self.library.set_destination(playlist, self.find_page.save_to.currentData())
        self._download_collection(playlist, f"“{song.title}”")

    def get_store_album(self, album, songs) -> None:
        from synclassic.sources import store

        playlist = store.get_album(self.library, album, songs)
        self.library.set_destination(playlist, self.find_page.save_to.currentData())
        self._download_collection(playlist, f"the album “{album.title}”")

    def make_genius(self, artist: str, title: str) -> None:
        from synclassic.sources import genius

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        path = self.library_path
        self.status_label.setText(f"Asking Last.fm for songs like “{title}”…")

        def work(task):
            library = Library(path)
            try:
                return genius.make(library, artist, title).id
            finally:
                library.close()

        def done(playlist_id):
            self._pending_key = playlist_id
            finalize(self.library)
            self.refresh()
            self.start_update([playlist_id], refresh_sources=False)

        def failed(error):
            self.status_label.setText("Synclassic")
            QMessageBox.information(self, "Genius", str(error))

        run_in_background(self, work, done, failed)

    def _virtual_ipod_track(self, item) -> None:
        number = getattr(self.player, "position", 0) + 1
        total = len(getattr(self.player, "order", []) or [])
        self.ipod_graphic.set_now_playing(item, number if item else 0, total)

    # --- new versions of Synclassic ---------------------------------------------------------------

    def check_for_updates(self, quiet: bool = True) -> None:
        """quiet: the daily check (says nothing unless there's something new, skipped versions stay quiet)."""
        from synclassic import app_update

        def work(task):
            if quiet:
                return app_update.check_now()
            release = app_update.latest()
            return release if release and app_update.is_newer(release.version) else False

        def show(release):
            if release:
                self._offer_update(release)
            elif not quiet:
                QMessageBox.information(self, "Check for Updates",
                                        f"You have the newest Synclassic ({__version__}).")

        def failed(error):
            if not quiet:
                QMessageBox.information(self, "Check for Updates", str(error))

        run_in_background(self, work, show, failed)

    def _offer_update(self, release) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from synclassic import app_update

        box = QMessageBox(QMessageBox.Icon.Information, "A new Synclassic",
                          f"Synclassic {release.version} is out (you have {__version__}).", parent=self)
        box.setInformativeText(app_update.how_to_get(release))
        if release.notes:
            box.setDetailedText(release.notes)
        download = box.addButton("Download" if app_update.standalone() else "See What's New",
                                 QMessageBox.ButtonRole.AcceptRole)
        skip = box.addButton("Skip This Version", QMessageBox.ButtonRole.RejectRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is download:
            QDesktopServices.openUrl(QUrl(release.download if app_update.standalone() else release.page))
        elif box.clickedButton() is skip:
            app_update.skip(release.version)

    # --- Lyrics (karaoke) and the Visualizer ----------------------------------------------------

    def set_visualizer_style(self, value: str) -> None:
        """MilkDrop or the bars (remembered); switches straight away when the visualizer is open."""
        from synclassic.config import save_settings

        settings = load_settings()
        settings.visualizer = value
        save_settings(settings)
        self.visualizer_styles[value].setChecked(True)
        if self.content.currentWidget() is self.now_playing and self.now_playing.mode == "visualizer":
            self.now_playing.show_mode("visualizer")
            self._load_now_playing(self.player.current)
        if value == "milkdrop" and self.now_playing.milkdrop_failed:
            self.say(f"MilkDrop: {self.now_playing.milkdrop_failed}")

    def _toggle_now_playing(self, mode: str) -> None:
        showing = self.content.currentWidget() is self.now_playing and self.now_playing.mode == mode
        if showing:
            self._close_now_playing()
            return
        self.content.setCurrentWidget(self.now_playing)
        self.now_playing.show_mode(mode)
        for act, button, which in ((self.karaoke_action, self.karaoke_button, "lyrics"),
                                   (self.visualizer_action, self.visualizer_button, "visualizer")):
            act.setChecked(which == mode)
            button.setChecked(which == mode)
        self.now_playing.set_playing(self.player.is_playing)
        self._load_now_playing(self.player.current)

    def _close_now_playing(self) -> None:
        if self.content.currentWidget() is self.now_playing:
            self.content.setCurrentWidget(self.stack)
        self.now_playing.stop()
        for act, button in ((self.karaoke_action, self.karaoke_button), (self.visualizer_action, self.visualizer_button)):
            act.setChecked(False)
            button.setChecked(False)

    def _load_now_playing(self, item) -> None:
        """Lyrics or the bars for the song that's playing (looked up in the background)."""
        if self.content.currentWidget() is not self.now_playing:
            return
        panel = self.now_playing
        if item is None:
            panel.set_song("", "", None)
            panel.lyrics_view.set_lyrics(None, "Play a song to see its lyrics here.")
            panel.visualizer.set_spectrum(None, "Play a song to see it here.")
            return
        panel.set_song(item.title, item.artist, self._cover_image(item))
        self._now_playing_item = item
        if panel.mode == "lyrics":
            panel.lyrics_view.set_lyrics(None, "Looking for lyrics…")

            def work(task):
                from synclassic import synced_lyrics

                return synced_lyrics.find(item.path, item.artist, item.title, item.album,
                                          round(item.length_ms / 1000), network=load_settings().lyrics)

            def show(found):
                if getattr(self, "_now_playing_item", None) is item:
                    panel.lyrics_view.set_lyrics(found, "" if found else "No lyrics found for this song.")

            run_in_background(self, work, show,
                              lambda error: panel.lyrics_view.set_lyrics(None, f"Couldn't get lyrics: {error}"))
        elif panel.uses_milkdrop():
            panel.milkdrop.set_wave(None)

            def work(task):
                from synclassic import spectrum

                return spectrum.decode_wave(item.path)

            def show(result):
                if getattr(self, "_now_playing_item", None) is item:
                    panel.milkdrop.set_wave(result)

            run_in_background(self, work, show, lambda error: self.say(f"Visualizer: {error}"))
        else:
            panel.visualizer.set_spectrum(None, "Listening…")

            def work(task):
                from synclassic import spectrum

                return spectrum.analyse(item.path)

            def show(result):
                if getattr(self, "_now_playing_item", None) is item:
                    panel.visualizer.set_spectrum(result)

            run_in_background(self, work, show,
                              lambda error: panel.visualizer.set_spectrum(None, f"Can't show this song: {error}"))

    def _cover_image(self, item):
        """A playing song's cover, for the Virtual iPod: from the iPod's artwork, or inside the file."""
        from PySide6.QtGui import QImage

        from synclassic.ipod import artwork as art
        from synclassic.ipod import browse

        try:
            if item.cover and self.ipod is not None:
                picture = browse.cover(self.ipod, item.cover)
                if picture is not None:
                    raw = picture.tobytes()
                    return QImage(raw, picture.width, picture.height, picture.width * 3,
                                  QImage.Format.Format_RGB888).copy()
            data = art.embedded_cover(item.path)
            return QImage.fromData(data) if data else None
        except OSError:
            return None

    def show_rewind(self) -> None:
        from synclassic.gui.rewind import RewindDialog

        contents = self.ipod_contents
        RewindDialog(self.library, list(contents.songs.values()) if contents else None, self).exec()

    def show_mini_player(self) -> None:
        from synclassic.gui.mini_player import MiniPlayer

        if self.mini_player is None:
            self.mini_player = MiniPlayer(self)
        self.mini_player.show()
        self.mini_player.raise_()

    def _lastfm_live(self) -> bool:
        from synclassic import lastfm

        return load_settings().lastfm_live and bool(lastfm.connected_user())

    def _lastfm_now_playing(self, item) -> None:
        if item is None or item.podcast or not item.artist or not self._lastfm_live():
            return
        from synclassic import lastfm

        def work(task):
            lastfm.Client.from_saved().now_playing(item.artist, item.title, item.album, item.album_artist,
                                                   round(item.length_ms / 1000))

        run_in_background(self, work, lambda result: None, lambda error: self.say(f"Last.fm: {error}"))

    def _lastfm_send_plays(self) -> None:
        """A song played here counted: send it (and anything waiting) to Last.fm now."""
        if not self._lastfm_live() or getattr(self, "_lastfm_sending", False):
            return
        from synclassic import scrobble

        self._lastfm_sending = True

        def done(result):
            self._lastfm_sending = False
            self._update_scrobble_count()

        def failed(error):
            self._lastfm_sending = False
            self.say(f"Last.fm: {error} (the plays wait for next time)")

        run_in_background(self, lambda task: scrobble.submit(), done, failed)

    def _finished_playing(self, item) -> None:
        if item.key and item.key[0] == "pod":
            self._podcasts().set_played(item.key[1], True)
            self.schedule_refresh()

    def _podcasts_menu(self, position) -> None:
        from synclassic.podcasts.store import Podcasts

        store: Podcasts = self._podcasts()
        page = self.podcasts_page
        episodes = [e for e in (store.episode(i) for i in page.selected("episode")) if e is not None]
        shows = [p for p in (store.podcast(i) for i in page.selected("show")) if p is not None]
        if not episodes and not shows:
            menu = QMenu(self)
            menu.addAction(self.subscribe_action)
            menu.addAction(self.podcasts_update_action)
            menu.exec(page.viewport().mapToGlobal(position))
            return
        menu = QMenu(self)
        actions = {}
        if episodes:
            actions["play"] = menu.addAction("Play")
            actions["play"].setEnabled(any(e.downloaded for e in episodes))
            actions["download"] = menu.addAction("Download")
            actions["download"].setEnabled(self.job is None and any(not e.downloaded for e in episodes))
            menu.addSeparator()
            actions["played"] = menu.addAction("Mark as Played")
            actions["unplayed"] = menu.addAction("Mark as New")
            menu.addSeparator()
            actions["remove"] = menu.addAction("Remove Download")
            actions["remove"].setEnabled(any(e.downloaded for e in episodes))
            actions["reveal"] = menu.addAction("Show in Finder")
            actions["reveal"].setEnabled(len(episodes) == 1 and episodes[0].downloaded)
        if shows:
            if episodes:
                menu.addSeparator()
            actions["refresh"] = menu.addAction("Update Podcast")
            actions["refresh"].setEnabled(self.job is None)
            keep_menu = menu.addMenu("Keep on iPod")
            current = shows[0].keep_on_ipod if len(shows) == 1 else None
            for count, label in ((1, "Newest episode"), (3, "3 newest unplayed"), (5, "5 newest unplayed"),
                                 (10, "10 newest unplayed"), (0, "None (don't put on iPod)")):
                act = keep_menu.addAction(label)
                act.setCheckable(True)
                act.setChecked(current == count)
                actions[f"keep{count}"] = act
            actions["show_folder"] = menu.addAction("Show in Finder")
            menu.addSeparator()
            actions["unsubscribe"] = menu.addAction("Unsubscribe…")
        chosen = menu.exec(page.viewport().mapToGlobal(position))
        if chosen is None:
            return
        name = next((k for k, v in actions.items() if v is chosen), "")
        music = load_settings().music_path
        if name == "play":
            first = next(e for e in episodes if e.downloaded)
            self._play_episode(first.id)
        elif name == "download":
            self.download_episodes([e.id for e in episodes if not e.downloaded])
        elif name in ("played", "unplayed"):
            for episode in episodes:
                store.set_played(episode.id, name == "played")
            self.refresh()
        elif name == "remove":
            for episode in episodes:
                if episode.downloaded:
                    self.player.stop_if_from(pathlib.Path(episode.file_path))
                    store.remove_download(episode.id)
            self.refresh()
        elif name == "reveal":
            reveal_in_finder(pathlib.Path(episodes[0].file_path))
        elif name == "refresh":
            self.update_podcasts([p.id for p in shows])
        elif name.startswith("keep"):
            for podcast in shows:
                store.set_keep(podcast.id, int(name[4:]))
            self.refresh()
        elif name == "show_folder":
            reveal_in_finder(store.show_folder(shows[0], music))
        elif name == "unsubscribe":
            names = ", ".join(f"“{p.title}”" for p in shows)
            answer = QMessageBox.question(
                self, "Unsubscribe",
                f"Unsubscribe from {names}? Its downloaded episodes are deleted from your Mac. Episodes Synclassic "
                "put on your iPod come off at the next sync.")
            if answer == QMessageBox.StandardButton.Yes:
                for podcast in shows:
                    self.player.stop_if_from(store.show_folder(podcast, music))
                    store.unsubscribe(podcast.id)
                self.refresh()

    # --- iPod ------------------------------------------------------------------------------------

    def _detect_ipod(self, choose=None) -> None:
        """Notice iPods being plugged in and out. With several, the one you picked stays chosen;
        one that's just been plugged in is shown. `choose`: a root to switch to."""
        from synclassic.ipod.device import find_ipods

        try:
            ipods = find_ipods()
        except OSError:
            ipods = []
        roots = [i.root for i in ipods]
        known = getattr(self, "_known_ipod_roots", None)
        self._known_ipod_roots = roots
        wanted = choose or self._ipod_root
        if known is not None:
            new = [r for r in roots if r not in known]
            if new and choose is None:
                wanted = new[0]
        ipod = next((i for i in ipods if i.root == wanted), ipods[0] if ipods else None)
        root = ipod.root if ipod else None
        if roots != known:
            self.ipod_picker.blockSignals(True)
            self.ipod_picker.clear()
            for each in ipods:
                self.ipod_picker.addItem(f"{each.name}  ({each.root.name})", str(each.root))
            self.ipod_picker.setVisible(len(ipods) > 1)
            self.ipod_picker.blockSignals(False)
        if root is not None:
            self.ipod_picker.setCurrentIndex(max(0, roots.index(root)))
        if root == self._ipod_root:
            return
        if self._ipod_root is not None and root != self._ipod_root:
            self.player.stop_if_from(self._ipod_root)
        self._ipod_root = root
        self.ipod = ipod
        self._show_ipod_choices()
        self.ipod_contents = None
        self.on_ipod_keys = set()
        self.ipod_graphic.set_contents(None)
        if ipod is not None and load_settings().sync_on_connect and not getattr(self, "_quitting", False):
            # Plugged in: Update & Sync by itself (it still asks before removing anything).
            QTimer.singleShot(1500, lambda: self.job is None and self.ipod is ipod and self.update_and_sync())
        if ipod is None and (self.current_key == IPOD or isinstance(self.current_key, tuple)):
            self.current_key = None
        self.refresh()
        self._load_ipod_contents()

    def _ipod_picked(self, index: int) -> None:
        root = self.ipod_picker.itemData(index)
        if root and (self.ipod is None or str(self.ipod.root) != root):
            if self.job is not None:
                QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
                self._detect_ipod()
                return
            self._detect_ipod(choose=pathlib.Path(root))

    def choose_ipod_playlists(self) -> None:
        from synclassic.gui.ipod_choices import PlaylistChoiceDialog

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "Plug in your iPod first.")
            return
        if PlaylistChoiceDialog(self.library, self.ipod, self).exec():
            self._show_ipod_choices()
            self.say(f"Saved what goes on {self.ipod.name}. It's used from the next sync.")

    def _show_ipod_choices(self) -> None:
        from synclassic.ipod import prefs

        if self.ipod is not None:
            try:
                self.ipod_choice_label.setText("Syncing: " + prefs.describe(self.library, self.ipod))
            except (OSError, sqlite3.Error):  # the iPod just went, or the window is closing
                self.ipod_choice_label.setText("")

    def _show_ipod(self) -> None:
        ipod = self.ipod
        if ipod is None:
            return
        from synclassic.ipod import rockbox

        self._show_ipod_choices()

        display = self.ipod_contents.name if self.ipod_contents else ipod.name
        self.ipod_name.setText(display)
        self.ipod_graphic.set_screen(display, "Reading…")
        self.rockbox_box.blockSignals(True)
        self.rockbox_box.setVisible(ipod.is_rockbox and ipod.database_path.is_file())
        self.rockbox_box.setChecked(rockbox.mode(ipod) == rockbox.ROCKBOX)
        self.rockbox_box.blockSignals(False)
        if not ipod.database_path.is_file():  # Rockbox only: no Apple database to read
            total, free = ipod.disk_usage()
            self._render_ipod_details([("Name", display), ("Firmware", "Rockbox" if ipod.is_rockbox else "unknown"),
                                       ("Capacity", f"{total / 1000**3:.1f} GB")])
            self.capacity.set_values(0, total - free, free)
            self.ipod_graphic.set_screen(display, "Rockbox" if ipod.is_rockbox else "No music database")
            return
        total, free = ipod.disk_usage()
        rows = [("Name", display), ("Model", ipod.model), ("Software Version", ipod.firmware or "unknown"),
                ("Capacity", f"{total / 1000**3:.1f} GB")]
        self._ipod_rows = rows
        self._render_ipod_details(rows)
        self.capacity.set_values(0, total - free, free)

        self.ipod_tech.setText("Checking…")
        self._load_ipod_details(ipod)

        def read(task):
            from synclassic.ipod import itunesdb

            from synclassic.ipod.browse import _kind

            db = itunesdb.parse(ipod.database_path.read_bytes())
            songs = itunesdb.songs(db)
            sizes = {"song": 0, "video": 0, "podcast": 0, "audiobook": 0, "other": 0}
            for song in songs:
                sizes[_kind(song.media_type)] += song.size
            playlists = [p for p in itunesdb.playlists(db, 2) if not p.is_master]
            return len(songs), sizes, len(playlists)

        def show(result):
            count, sizes, playlists = result
            self._render_ipod_details(self._ipod_rows + [("Songs", f"{count:,}"), ("Playlists", str(playlists))])
            media = sizes["song"] + sizes["other"] + sizes["video"] + sizes["podcast"] + sizes["audiobook"]
            self.capacity.set_values(sizes["song"] + sizes["other"], max(0, total - free - media), free,
                                     video=sizes["video"], podcasts=sizes["podcast"], audiobooks=sizes["audiobook"])
            self.ipod_graphic.set_screen(display, f"{count:,} songs\n{playlists} playlists")

        run_in_background(self, read, show, lambda error: self.ipod_graphic.set_screen(ipod.name, "Can't read music"))

    def _load_ipod_details(self, ipod) -> None:
        from synclassic.ipod import sync as ipod_sync
        from synclassic.ipod.check import check

        def work(task):
            report = check(ipod)
            state = ipod_sync.load_state(ipod)
            return report, state.get("last_sync"), len(ipod_sync.list_backups(ipod))

        def show(result):
            report, last_sync, backups = result
            yes = f"<span style='color:{theme.c('good')}'>✓</span>"
            no = f"<span style='color:{theme.c('bad')}'>✗</span>"
            rows = [
                ("Serial number", ipod.sysinfo.get("pszSerialNumber", "unknown")),
                ("Database", f"{report.database_size / 1024:,.0f} KB · sections {', '.join(map(str, report.sections))} · "
                             f"rebuilds exactly {yes if report.round_trip_ok else no}"),
                ("Library", f"{report.songs:,} songs, {report.videos} videos, {report.podcasts} podcast episodes"),
                ("Album artwork", f"{report.artwork_images:,} images, "
                                  + ", ".join(f"{w}×{h}" for _, w, h in report.artwork_sizes) if report.artwork_db else "none"),
                ("Leftover files", f"{report.unlisted_files}" + (" (Clean Up… can fix this)" if report.unlisted_files else "")),
                ("Missing files", f"{len(report.missing_files)}" + (" (Clean Up… can fix this)" if report.missing_files else "")),
                ("Size doesn't match the file", f"{len(report.wrong_sizes)}" + (" (the iPod may stop these early)"
                                                                     if report.wrong_sizes else "")),
                ("Plays not yet saved", "yes (saved at the next change or sync)" if report.play_counts_file else "no"),
                ("Last Synclassic sync", (last_sync or "never").replace("T", " ")),
                ("Backups", f"{backups} (Backups… to restore one)"),
                ("Safe to manage", yes if report.safe_to_manage else f"{no} " + "; ".join(report.problems)),
            ]
            cells = "".join(f"<tr><td style='color:{theme.c('dim')}; padding:1px 10px 1px 0'>{k}</td><td>{v}</td></tr>"
                            for k, v in rows)
            self.ipod_tech.setText(f"<table>{cells}</table>")

        run_in_background(self, work, show, lambda error: self.ipod_tech.setText(f"Couldn't check: {error}"))

    def _render_ipod_details(self, rows) -> None:
        cells = "".join(
            f"<tr><td align='right' style='color:{theme.c('dim')}; padding:2px 10px 2px 0'>{k}:</td>"
            f"<td style='padding:2px 0'>{v}</td></tr>"
            for k, v in rows
        )
        self.ipod_details.setText(f"<table>{cells}</table>")

    def eject_ipod(self) -> None:
        from synclassic.ipod import sync as ipod_sync

        if self.ipod is None:
            QMessageBox.information(self, "No iPod", "There's no iPod connected.")
            return
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        self.player.stop_if_from(self.ipod.root)
        ipod = self.ipod
        self.status_label.setText("Ejecting…")
        self.lcd.secondary.setText(ipod.name)

        def finished(result, forced=False):
            self.say(result.message)
            if result.ok:
                self.status_label.setText("Ejected")
                self.lcd.secondary.setText("You can unplug the iPod.")
                self._detect_ipod()
                return
            self.status_label.setText("Couldn't eject the iPod")
            self.lcd.secondary.setText(result.blocked_by or "See Show Activity for details")
            if forced:
                QMessageBox.warning(self, "Couldn't eject", result.message)
                return
            who = (f"macOS's device helper ({result.blocked_by})" if result.blocked_by.startswith("AMP")
                   else (result.blocked_by or "Another app"))
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Couldn't eject")
            box.setText("The iPod is still in use, so it couldn't be ejected.")
            box.setInformativeText(
                f"{who} is holding it. That usually passes in a few seconds. Everything Synclassic "
                "wrote is already saved on the iPod, so forcing the eject is safe.")
            box.setDetailedText(result.message)
            force = box.addButton("Force Eject", QMessageBox.ButtonRole.DestructiveRole)
            again = box.addButton("Try Again", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(again)
            box.exec()
            if box.clickedButton() is again:
                QTimer.singleShot(0, self.eject_ipod)
            elif box.clickedButton() is force:
                self.status_label.setText("Ejecting…")
                run_in_background(self, lambda task: ipod_sync.eject_ipod(ipod, force=True),
                                  lambda r: finished(r, forced=True), lambda error: self.say(error))

        run_in_background(self, lambda task: ipod_sync.eject_ipod(ipod), finished, lambda error: self.say(error))

    # --- menus --------------------------------------------------------------------------------

    def _selected_track_ids(self) -> list[int]:
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in self.table.selectedItems()]

    def _table_menu(self, position) -> None:
        ids = self._selected_track_ids()
        if not ids:
            return
        menu = QMenu(self)
        pick = menu.addAction("Choose version…")
        pick.setEnabled(len(ids) == 1)
        retry = menu.addAction("Search again automatically")
        genius = menu.addAction("Make Genius Playlist")
        genius.setEnabled(len(ids) == 1)
        genius.setToolTip("A playlist of 25 songs that go well with this one (from Last.fm)")
        own = menu.addAction("Use My Own File…")
        own.setEnabled(len(ids) == 1)
        own.setToolTip("For a song YouTube doesn't have: use an audio file from your Mac")
        menu.addSeparator()
        info = menu.addAction("Get Info…")
        current = self._current_playlist()
        others = [p for p in self.library.playlists() if current is None or p.id != current.id]
        add_menu = menu.addMenu("Add to Playlist")
        targets: dict = {}
        for other in others:
            targets[add_menu.addAction(other.name)] = ("add", other)
        add_menu.addSeparator()
        new_playlist = add_menu.addAction("New Playlist from Selection…")
        move_menu = None
        if current is not None:
            move_menu = menu.addMenu("Move to Playlist")
            move_menu.setToolTip(f"Take the songs out of “{current.name}” and put them in another playlist")
            for other in others:
                targets[move_menu.addAction(other.name)] = ("move", other)
            move_menu.setEnabled(bool(others))
        remove_from = menu.addAction(f"Remove from “{current.name}”") if current is not None else None
        to_top = to_bottom = original_order = None
        if current is not None:
            menu.addSeparator()
            to_top = menu.addAction("Move to Top")
            to_bottom = menu.addAction("Move to Bottom")
            if current.spec.kind != "mine" and self.library.has_your_order(current):
                original_order = menu.addAction("Back to the Original Order")
                original_order.setToolTip("Forget the order you put the songs in; the playlist's own order comes "
                                          "back when it's updated (now)")
        menu.addSeparator()
        reveal = menu.addAction("Show in Finder")
        item = self.library.track(ids[0])
        reveal.setEnabled(bool(item and item.has_file))
        chosen = menu.exec(self.table.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen in targets:
            how, target = targets[chosen]
            self.put_in_playlist(ids, target, move_from=current if how == "move" else None)
            return
        if chosen == new_playlist:
            self.new_playlist_from(ids)
            return
        if remove_from is not None and chosen == remove_from:
            self.remove_from_playlist(ids, current)
            return
        if current is not None and chosen in (to_top, to_bottom):
            order = self.library.playlist_track_ids(current)
            self.reorder_songs(ids, order[0] if chosen == to_top and order else None)
            return
        if original_order is not None and chosen == original_order:
            self.library.forget_your_order(current)
            self.start_update([current.id])
            return
        if chosen == info:
            self.library_get_info(ids)
            return
        if chosen == pick:
            self.pick_selected()
        elif chosen == retry:
            for track_id in ids:
                own = (item := self.library.track(track_id)) is not None and item.status == "local"
                # Your own file is let go of (never changed or deleted); a download takes its place.
                fields = {"file_path": None} if own else {}
                self.library.update_track(track_id, status="pending", manual=False, error=None, **fields)
            self.refresh()
            self.start_update(self._playlist_ids_for_view(), refresh_sources=False)
        elif chosen == own and item is not None:
            self.use_own_file(item)
        elif chosen == genius and item is not None:
            self.make_genius(item.track.artist, item.track.title)
        elif chosen == reveal and item and item.file_path:
            reveal_in_finder(pathlib.Path(item.file_path))

    # --- your own changes to playlists and songs ---------------------------------------------

    def rate_songs(self, track_id: int, stars: int) -> None:
        """A click in the Rating column: that song, or all selected songs if it's one of them. The
        rating goes on the iPod at the next sync."""
        selected = [it.data(0, Qt.ItemDataRole.UserRole) for it in self.table.selectedItems()]
        ids = selected if track_id in selected else [track_id]
        self.library.set_rating(ids, stars)
        for row in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(row)
            if item.data(0, Qt.ItemDataRole.UserRole) in ids:
                item.setData(7, STARS_ROLE, stars)

    def _rate_ipod_songs(self, table, index, stars: int) -> None:
        """A click in the iPod page's Rating column: saved on the iPod straight away (and it comes back
        to your library at the next sync)."""
        from synclassic.ipod import manage
        from synclassic.gui.ipod_views import SONG_ID_ROLE

        song_id = index.data(SONG_ID_ROLE)
        selected = table.selected_ids()
        ids = selected if song_id in selected else [song_id]
        self._ipod_edit("Rating…", lambda ipod, backup: manage.edit_songs(ipod, ids, {"rating": stars}, backup))

    def reorder_songs(self, ids: list[int], before) -> None:
        """Move songs within the playlist on screen (dragged, or Move to Top/Bottom). The order is kept
        when the playlist is updated, and goes on the iPod at the next sync."""
        playlist = self._current_playlist()
        if playlist is None:
            return
        self.library.move_in_playlist(playlist, ids, before)
        self.refresh()
        self.table.clearSelection()
        moved = set(ids)
        for row in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(row)
            if item.data(0, Qt.ItemDataRole.UserRole) in moved:
                item.setSelected(True)

    def put_in_playlist(self, ids: list[int], target, move_from=None) -> None:
        """Add songs to a playlist (or move them there). Kept that way when the playlists are updated."""
        added = self.library.add_to_playlist(target, ids)
        moved = self.library.remove_from_playlist(move_from, ids) if move_from is not None else 0
        finalize(self.library)
        songs = f"{len(ids)} song{'s' if len(ids) != 1 else ''}"
        if move_from is not None:
            self.say(f"Moved {songs} from “{move_from.name}” to “{target.name}”.")
        else:
            self.say(f"Added {added} of {songs} to “{target.name}”" + (" (the rest were already there)." if added < len(ids) else "."))
        self.status_label.setText(f"“{target.name}”: {added} added" + (f", {moved} moved out of “{move_from.name}”" if move_from else ""))
        self.refresh()

    def new_playlist_from(self, ids: list[int]) -> None:
        name, ok = QInputDialog.getText(self, "New Playlist", "Name of the new playlist:", text="My Playlist")
        if not ok or not name.strip():
            return
        playlist = self.library.new_playlist(name.strip(), ids)
        finalize(self.library)
        self.say(f"Made “{playlist.name}” with {len(ids)} song{'s' if len(ids) != 1 else ''}.")
        self._pending_key = playlist.id
        self.refresh()

    def add_own_songs(self, paths: list[str] | None = None) -> None:
        """Songs you have (files, or folders dropped from Finder) into a playlist; never copied."""
        from PySide6.QtWidgets import QFileDialog

        from synclassic import own_songs
        from synclassic.convert import AUDIO

        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Add Songs from Your Mac", str(pathlib.Path.home() / "Music"),
                "Music (" + " ".join(f"*{ext}" for ext in sorted(AUDIO)) + ")")
        if not paths:
            return
        self.say("Reading your songs' details…")

        def show(tracks) -> None:
            if not tracks:
                QMessageBox.information(self, "Add Songs", "No music files there that Synclassic can add.")
                return
            self._choose_own_songs(own_songs.look_up(self.library, tracks))

        run_in_background(self, lambda task: own_songs.read_songs(paths, task.should_stop), show,
                          lambda error: self.say(f"Couldn't read the songs: {error}"))

    def _choose_own_songs(self, songs) -> None:
        from PySide6.QtWidgets import QDialog

        from synclassic import own_songs
        from synclassic.gui.add_songs_dialog import AddSongsDialog

        current = self._current_playlist()
        dialog = AddSongsDialog(songs, self.library.playlists(), current.id if current else None, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        target = dialog.target()
        playlist = self.library.new_playlist(target) if isinstance(target, str) else target
        counts = own_songs.add(self.library, songs, dialog.choices(), playlist, dialog.changes())
        finalize(self.library)
        parts = [f"{counts[own_songs.ADD]} added"]
        if counts[own_songs.USE]:
            parts.append(f"{counts[own_songs.USE]} used for songs waiting to download")
        if counts[own_songs.EXISTING]:
            parts.append(f"{counts[own_songs.EXISTING]} already in Synclassic")
        if counts[own_songs.SKIP]:
            parts.append(f"{counts[own_songs.SKIP]} left out")
        self.say(f"“{playlist.name}”: " + ", ".join(parts) + ". Your files stay where they are.")
        self._pending_key = playlist.id
        self.refresh()

    def remove_from_playlist(self, ids: list[int], playlist) -> None:
        removed = self.library.remove_from_playlist(playlist, ids)
        finalize(self.library)
        self.say(f"Took {removed} song{'s' if removed != 1 else ''} out of “{playlist.name}” (they stay out when it's "
                 "updated; the files stay if another playlist has them).")
        self.refresh()

    def library_get_info(self, ids: list[int] | None = None) -> None:
        """Change songs' details. They stay when playlists are updated, go into Synclassic's own files,
        and onto the iPod at the next sync."""
        from types import SimpleNamespace

        from synclassic import tagging
        from synclassic.gui.maintenance_dialogs import InfoDialog

        ids = ids if ids is not None else self._selected_track_ids()
        items = [i for i in (self.library.track(t) for t in ids) if i is not None]
        if not items:
            return
        songs = []
        for item in items:
            track = item.track
            songs.append(SimpleNamespace(
                title=track.title, artist=track.artist, album=track.album or "",
                album_artist=track.album_artist or "", genre=track.genre or "",
                year=int(track.year) if track.year.isdigit() else 0,
                track_number=track.track_number or 0, disc_number=track.disc_number or 0))
        summary = None
        if len(items) == 1:
            item = items[0]
            summary = [("Status", STATUS.get(status_of(item), item.status)),
                       ("File", item.file_path or "none on this Mac"),
                       ("From", item.track.spotify_id and f"Spotify ({item.track.spotify_id})" or "your file or playlist")]
        dialog = InfoDialog(songs, self, summary_rows=summary,
                            note="Your changes stay when the playlist is updated, and go on the iPod at "
                                 "the next sync. Files that are yours (music folders) aren't changed.")
        if dialog.exec() != InfoDialog.DialogCode.Accepted:
            return
        changes = dialog.changes()
        if not changes:
            return
        problems = []
        for item in items:
            track = self.library.edit_track(item.id, changes)
            if track is not None and item.editable_file:
                try:
                    tagging.update_details(pathlib.Path(item.file_path), track)  # type: ignore[arg-type]
                except Exception as error:  # the details are still saved in Synclassic
                    problems.append(f"{item.track.display()}: {error}")
        finalize(self.library)
        self.say(f"Saved the details of {len(items)} song{'s' if len(items) != 1 else ''}"
                 + (" (they go on the iPod at the next sync)." if self.ipod is not None else "."))
        for problem in problems:
            self.say(f"  couldn't change the file: {problem}")
        self.refresh()

    def use_own_file(self, item) -> None:
        from PySide6.QtWidgets import QFileDialog

        from synclassic.update import OWN_FILE_TYPES, use_own_file

        path, _ = QFileDialog.getOpenFileName(
            self, f"Choose a file for “{item.track.display()}”", str(pathlib.Path.home() / "Music"),
            "Audio (" + " ".join(f"*{ext}" for ext in OWN_FILE_TYPES) + ")")
        if not path:
            return
        try:
            saved = use_own_file(self.library, item, pathlib.Path(path), load_settings())
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Couldn't use that file", str(error))
            return
        finalize(self.library)
        self.say(f"{item.track.display()}: using your file ({saved.name})")
        self.refresh()

    def _sidebar_menu(self, position) -> None:
        row = self.sidebar.itemAt(position)
        if row is not None and not row.data(0, SECTION_ROLE):
            key = row.data(0, Qt.ItemDataRole.UserRole)
            if key == PODCASTS:
                menu = QMenu(self)
                menu.addAction(self.podcasts_update_action)
                menu.addAction(self.subscribe_action)
                menu.exec(self.sidebar.viewport().mapToGlobal(position))
                return
            if key == IPOD or isinstance(key, tuple):
                self._ipod_source_menu(key, self.sidebar.viewport().mapToGlobal(position))
                return
        if not row or row.data(0, SECTION_ROLE) or row.data(0, Qt.ItemDataRole.UserRole) in SPECIAL:
            return
        playlist = next((p for p in self.library.playlists() if p.id == row.data(0, Qt.ItemDataRole.UserRole)), None)
        if not playlist:
            return
        menu = QMenu(self)
        update = menu.addAction("Update")
        update.setEnabled(self.job is None)
        update_sync = menu.addAction("Update && Sync This Playlist")
        update_sync.setToolTip("Update it, then sync just this playlist to the iPod (the others stay as they are)")
        update_sync.setEnabled(self.job is None and self.ipod is not None)
        retry = menu.addAction("Retry songs that failed or weren't found")
        retry.setEnabled(self.job is None)
        menu.addSeparator()
        rename = menu.addAction("Rename…")
        reveal = menu.addAction("Show playlist file in Finder")
        from synclassic import destinations

        save_menu = menu.addMenu("Save New Songs To")
        save_actions = {}
        current = playlist.destination
        for value, text in [("", f"Default ({destinations.CHOICES[destinations.default()]})"),
                            *destinations.CHOICES.items()]:
            act = save_menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(current == value)
            save_actions[act] = value
        replace = menu.addAction("Replace on iPod at Next Sync")
        replace.setToolTip("Make the iPod's playlist of this name exactly Synclassic's version, even if songs "
                           "aren't all ready or some would be taken out of it (they stay on the iPod)")
        replace.setEnabled(self.ipod is not None)
        menu.addSeparator()
        remove = menu.addAction("Remove playlist…")
        chosen = menu.exec(self.sidebar.viewport().mapToGlobal(position))
        if chosen == replace and self.ipod is not None:
            from synclassic.ipod import prefs
            from synclassic.ipod.sync import playlist_key

            asked = prefs.load(self.ipod).replace
            prefs.update(self.ipod, replace=sorted(set(asked) | {playlist_key(playlist)}))
            self.say(f"“{playlist.name}” is replaced on {self.ipod.name} at the next sync.")
            self.sync_ipod()
            return
        if chosen in save_actions:
            self.library.set_destination(playlist, save_actions[chosen])
            where = destinations.CHOICES[destinations.of_playlist(playlist)]
            self.say(f"“{playlist.name}”: new songs go to {where[0].lower() + where[1:]}.")
            if destinations.of_playlist(playlist) != destinations.MAC:
                self._send_new_songs_to_ipod([playlist.id])
        elif chosen == update:
            self.start_update([playlist.id])
        elif chosen == update_sync:
            self.update_and_sync_playlist(playlist)
        elif chosen == retry:
            self.start_update([playlist.id], retry_failed=True, refresh_sources=False)
        elif chosen == rename:
            name, ok = QInputDialog.getText(self, "Rename playlist", "New name:", text=playlist.name)
            if ok and name.strip():
                self.library.rename_playlist(playlist, name.strip())
                finalize(self.library)
                self.refresh()
        elif chosen == reveal:
            folder = playlist_writer.playlists_dir(load_settings().music_path)
            files = list(folder.glob("*.m3u8"))
            match = next((f for f in files if f.stem.lower() == playlist.name.lower()), None)
            reveal_in_finder(match or folder)
        elif chosen == remove:
            answer = QMessageBox.question(
                self, "Remove playlist",
                f"Stop syncing “{playlist.name}”? Its downloaded songs stay on your Mac.",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.library.remove_playlist(playlist)
                finalize(self.library)
                self.current_key = None
                self.refresh()

    def _playlist_ids_for_view(self) -> list[int] | None:
        return None if self.current_key in SPECIAL else [self.current_key]

    # --- actions ------------------------------------------------------------------------------

    def pick_selected(self) -> None:
        ids = self._selected_track_ids()
        if len(ids) != 1:
            return
        if open_picker(self, self.library_path, ids[0]):
            finalize(self.library)
            self.say("Saved your pick.")
        self.refresh()

    def check_ipod(self) -> None:
        from synclassic.ipod.check import check, format_report
        from synclassic.ipod.device import find_ipods

        chosen_root = self.ipod.root if self.ipod is not None else None

        def work(task):
            ipods = find_ipods()
            ipod = next((i for i in ipods if i.root == chosen_root), ipods[0] if ipods else None)
            if ipod is None:
                return None
            report = check(ipod)
            return [(format_report(report), report.safe_to_manage)]

        def show(result):
            self.ipod_action.setEnabled(True)
            self.status_label.setText("Ready")
            if not result:
                QMessageBox.information(self, "No iPod found", "Plug in your iPod and wait until it appears in Finder, then try again.")
                return
            lines, safe = result[0]
            box = QMessageBox(self)
            box.setWindowTitle("iPod check")
            box.setIcon(QMessageBox.Icon.Information if safe else QMessageBox.Icon.Warning)
            box.setText("Your iPod looks good. Nothing was changed." if safe else "Synclassic found a problem. Nothing was changed.")
            box.setDetailedText("\n".join(lines))
            box.setInformativeText("\n".join(l for l in lines[:6] + lines[-2:]))
            box.exec()

        self.ipod_action.setEnabled(False)
        self.status_label.setText("Reading your iPod…")
        run_in_background(self, work, show, lambda error: (self.ipod_action.setEnabled(True), self._job_failed(error)))

    def update_sync_menu(self) -> QMenu:
        """What the Update & Sync button offers: nothing starts until one is picked."""
        menu = QMenu(self)
        plugged = self.ipod is not None
        now = menu.addAction("Sync iPod Now")
        now.setToolTip("Put what's already downloaded on the iPod (no Spotify check; shows what will change first)")
        now.setEnabled(plugged)
        now.triggered.connect(self.sync_action.trigger)
        playlist = self._current_playlist()
        if playlist is not None:
            one = menu.addAction(f"Update && Sync “{playlist.name.replace('&', '&&')}”")
            one.setToolTip("Check just this playlist, download what's new, then sync just it")
            one.setEnabled(plugged)
            one.triggered.connect(lambda: self.update_and_sync_playlist(playlist))
        menu.addSeparator()
        menu.addAction(self.update_sync_action)
        if not plugged:
            menu.addSeparator()
            menu.addAction("Plug in your iPod to sync").setEnabled(False)
        menu.setToolTipsVisible(True)
        return menu

    def update_and_sync(self) -> None:
        if self.job is not None:
            return

        def then():
            self._detect_ipod()
            if self.ipod is None:
                self.status_label.setText("Updated. Plug in your iPod to sync.")
                return
            self.sync_ipod(quick=True)

        self.start_update(None, after=then)

    def update_and_sync_playlist(self, playlist: LibraryPlaylist) -> None:
        """Update one playlist, then sync just it to the iPod (every other playlist stays as it is)."""
        from synclassic.ipod.sync import playlist_key

        if self.job is not None or self.ipod is None:
            return
        key = playlist_key(playlist)

        def then():
            self._detect_ipod()
            if self.ipod is None:
                self.status_label.setText("Updated. Plug in your iPod to sync.")
                return
            self.sync_ipod(quick=True, only=key)

        self.start_update([playlist.id], after=then)

    def sync_ipod(self, quick: bool = False, only: str | None = None) -> None:
        """Preview, confirm and sync. quick=True (Update & Sync) skips the confirmation when the
        sync only adds things; removals and playlist take-overs are always shown first. `only`
        (a playlist_key): sync just that playlist."""
        from synclassic.ipod import sync as ipod_sync
        from synclassic.ipod.check import check, format_report
        from synclassic.ipod.device import find_ipods

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current update to finish, or press Stop.")
            return
        path = self.library_path

        chosen_root = self.ipod.root if self.ipod is not None else None

        def prepare(task):
            from synclassic.ipod import rockbox

            ipods = find_ipods()
            ipod = next((i for i in ipods if i.root == chosen_root), ipods[0] if ipods else None)
            if ipod is None:
                return None
            if rockbox.mode(ipod) == rockbox.ROCKBOX:
                if only is not None:
                    return ("message", "Syncing one playlist works with Apple's firmware. For Rockbox, use Sync "
                                       "iPod (all playlists).")
                library = Library(path)
                try:
                    return ("plan", rockbox.make_plan(library, ipod))
                finally:
                    library.close()
            report = check(ipod)
            if not report.safe_to_manage:
                return ("unsafe", format_report(report))
            library = Library(path)
            try:
                return ("plan", ipod_sync.make_plan(library, ipod, only=only))
            except ipod_sync.SyncError as error:
                return ("message", str(error))
            finally:
                library.close()

        def show(result):
            self._set_idle("Ready")
            if result is None:
                QMessageBox.information(self, "No iPod found", "Plug in your iPod and wait until it appears in Finder, then try again.")
                return
            kind, value = result
            if kind == "message":
                QMessageBox.information(self, "Sync iPod", value)
                return
            if kind == "unsafe":
                box = QMessageBox(QMessageBox.Icon.Warning, "Can't sync", "The iPod check found a problem, so nothing was changed.", parent=self)
                box.setDetailedText("\n".join(value))
                box.exec()
                return
            plan = value
            lines = plan.summary()
            waiting = getattr(plan, "waiting", [])  # Rockbox plans never wait
            for planned in waiting:
                self.say(f"⏸ {planned.wait_reason()}")
            if not plan.has_changes:
                if quick:
                    self.status_label.setText(
                        f"“{waiting[0].library.name}” is waiting on the iPod: use iPod → Sync to review it" if waiting
                        else "Your iPod is up to date")
                    return
                if not waiting:
                    QMessageBox.information(self, "iPod is up to date", "\n".join(lines[1:]))
                    return
            if not plan.fits:
                box = QMessageBox(QMessageBox.Icon.Warning, "Not enough space", "\n".join(lines[:14]), parent=self)
                if len(lines) > 14:
                    box.setDetailedText("\n".join(lines))
                choose = box.addButton("Choose Playlists…", QMessageBox.ButtonRole.ActionRole)
                box.addButton(QMessageBox.StandardButton.Close)
                box.exec()
                if box.clickedButton() is choose:
                    self.choose_ipod_playlists()
                return
            if quick and plan.only_adds:
                self._apply_sync(plan)
                return
            if isinstance(plan, ipod_sync.Plan):
                self._review_sync(plan)
                return
            box = QMessageBox(QMessageBox.Icon.Question, "Sync iPod", "\n".join(lines[:1] + lines[1:12]), parent=self)
            box.setInformativeText("The iPod's database is backed up first. Sync now?")
            if len(lines) > 12:
                box.setDetailedText("\n".join(lines))
            box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok)
            box.button(QMessageBox.StandardButton.Ok).setText("Sync")
            if box.exec() == QMessageBox.StandardButton.Ok:
                self._apply_sync(plan)

        self._set_busy("Reading your iPod…")
        self.stop_action.setEnabled(False)
        run_in_background(self, prepare, show, self._job_failed)

    def _review_sync(self, plan) -> None:
        """The sync preview window: Sync, replace a waiting playlist anyway, or see songs not found."""
        from synclassic.gui.sync_plan_dialog import SyncPlanDialog
        from synclassic.ipod import prefs

        dialog = SyncPlanDialog(plan, self)
        accepted = dialog.exec()
        if dialog.show_not_found:
            self._pending_key = ATTENTION
            self.refresh()
            self.say("Double-click a song to listen to the choices and pick the right one, then sync again.")
            return
        if dialog.replace:
            asked = prefs.load(plan.ipod).replace
            prefs.update(plan.ipod, replace=sorted(set(asked) | set(dialog.replace)))
            QTimer.singleShot(0, lambda: self.sync_ipod(only=getattr(plan, "only_key", None)))  # again, replaced
            return
        if accepted:
            self._apply_sync(plan)

    def _apply_sync(self, plan) -> None:
        from synclassic.ipod import sync as ipod_sync

        path = self.library_path

        waiting = [p.wait_reason() for p in getattr(plan, "waiting", [])]

        def work(task: Task):
            from synclassic.ipod import rockbox

            library = Library(path)
            try:
                apply = rockbox.apply if isinstance(plan, rockbox.RockboxPlan) else ipod_sync.apply_plan
                apply(library, plan, task.say, should_stop=task.should_stop,
                      progress=lambda n, total, text: task.progress.emit(n, total, text))
                return {"summary": "iPod synced.", "ipod": plan.ipod}
            finally:
                library.close()

        def done(result):
            self._sync_animation(False)
            self._load_ipod_contents()
            if load_settings().sync_sound:
                from synclassic.gui.sounds import play_chime

                play_chime()
            if load_settings().scrobble_after_sync:
                QTimer.singleShot(50, lambda: self.scrobble_now(quiet=True))
            QTimer.singleShot(100, self._send_otg_to_spotify)
            text = "Your iPod is synced."
            if waiting:
                text += "\n\n" + "\n".join(waiting)
            answer = QMessageBox.question(self, "Sync complete", text + "\n\nEject it now?")
            if answer == QMessageBox.StandardButton.Yes:
                QTimer.singleShot(0, self.eject_ipod)

        self._sync_animation(True)
        self._run_job("Syncing iPod…", work, done, verb="Copying to iPod")
        self.job.task.progress.connect(
            lambda n, total, text: self.ipod_graphic.set_syncing(min(1.0, n / total) if total > 0 else 0.0))
        self.job.failed.connect(lambda error: self._sync_animation(False))

    def _sync_animation(self, on: bool) -> None:
        """While syncing: the iPod's source-list icon turns into spinning sync arrows, and the iPod
        drawing says "Do not disconnect." with the progress (as iTunes 7 did)."""
        self._syncing = on
        self.ipod_graphic.set_syncing(0.0 if on else None)
        if on:
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
        self.refresh()

    def _spin(self) -> None:
        from synclassic.gui.widgets import SPIN

        SPIN["angle"] = (SPIN["angle"] + 9) % 360
        self.sidebar.viewport().update()
        if self.ipod_graphic.isVisible():
            self.ipod_graphic.update()

    def show_walkthrough(self) -> None:
        """Help → Show Welcome Walkthrough…: the first-run guide, again."""
        from synclassic.gui.setup_assistant import SetupAssistant

        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current task to finish first.")
            return
        assistant = SetupAssistant(self)
        assistant.exec()
        assistant.follow_up(self)
        self.refresh()

    def start_find_music(self, query: str = "") -> None:
        """Open Find Music, looking up `query` if there is one (the walkthrough's search box)."""
        self.current_key = FIND
        self._show_current()
        if query:
            self.find_page.query.setText(query)
            self.find_page.search()

    def open_settings(self) -> None:
        before = load_settings().folder_layout
        SettingsDialog(self).exec()
        self._apply_menu_bar_player()
        if load_settings().folder_layout != before:
            if self.job is not None:
                self.say("The new folder layout will be applied after the current update.")
                return
            self.status_label.setText("Arranging folders…")
            QApplication.processEvents()
            finalize(self.library)
            self.say(f"Folders arranged by {'playlist' if load_settings().folder_layout == 'playlist' else 'artist and album'}.")
            self.status_label.setText("Ready")
            self.refresh()

    def add_playlists(self, prefill: str = "") -> None:
        if self.job is not None:
            QMessageBox.information(self, "Busy", "Wait for the current update to finish, or press Stop.")
            return
        dialog = AddDialog(self, open_settings=self.open_settings, prefill=prefill)
        if dialog.exec() != AddDialog.DialogCode.Accepted:
            return
        if dialog.song_files:  # music files: into a playlist you pick, not a playlist of their own
            self.add_own_songs(dialog.song_files)
            return
        inputs, name, download = dialog.inputs, dialog.name, dialog.download_now.isChecked()
        save_to = dialog.save_to.currentData()
        path = self.library_path
        problems: list[str] = []

        def work(task: Task):
            library = Library(path)
            try:
                client = _spotify_client(task)
                added = add_inputs(library, inputs, name, client, task.say, self._full_reader(), problems)
                from synclassic import destinations

                if save_to != destinations.default():
                    for playlist in added:
                        library.set_destination(playlist, save_to)
                task.changed.emit()
                if added and download:
                    _download(library, task, added, retry_failed=False)
                finalize(library)
                return [p.id for p in added]
            finally:
                library.close()

        def done(ids):
            if problems:  # said in the window, not only in the activity log
                QMessageBox.warning(self, "Couldn't Add the Playlist" if len(problems) == 1 else "Couldn't Add Some Playlists",
                                    "\n\n".join(problems))
            if ids:
                self.current_key = ids[0]
                if download:
                    QTimer.singleShot(0, lambda: self._send_new_songs_to_ipod(ids))

        self._run_job("Adding…", work, done)

    def _send_new_songs_to_ipod(self, playlist_ids) -> None:
        """For playlists saved to the iPod too: copy what was just downloaded to the connected iPod
        (a sync that only adds goes ahead by itself; anything it would remove is asked first)."""
        from synclassic import destinations

        if self.ipod is None or self.job is not None:
            return
        playlists = [p for p in self.library.playlists() if playlist_ids is None or p.id in playlist_ids]
        if destinations.wants_ipod(playlists):
            self.say("Copying the new songs to the iPod…")
            self.sync_ipod(quick=True)

    def _update_current(self) -> None:
        if self.current_key == ATTENTION:  # Search All Again
            for item in self.library.tracks_in_playlists():
                if item.status in ("unmatched", "failed"):
                    self.library.update_track(item.id, status="pending", error=None)
            self.refresh()
            self.start_update(None, refresh_sources=False)
            return
        if self.current_key not in SPECIAL:
            self.start_update([self.current_key])

    def start_update(
        self, playlist_ids: list[int] | None, retry_failed: bool = False, refresh_sources: bool = True, after=None
    ) -> None:
        """Check playlists and download. `after()` runs once it finishes (unless it was stopped)."""
        if self.job is not None:
            return
        path = self.library_path
        chosen_root = self.ipod.root if self.ipod is not None else None

        def work(task: Task):
            from synclassic.background import update_lock

            with update_lock() as ok:
                if not ok:
                    task.say("The background update is running; try again in a few minutes.")
                    return {"summary": "A background update is running; try again in a few minutes."}
                return update(task)

        def update(task: Task):
            library = Library(path)
            try:
                if playlist_ids is None and refresh_sources:  # Update All: podcasts too
                    _update_podcasts(library, task)
                playlists = [p for p in library.playlists() if playlist_ids is None or p.id in playlist_ids]
                if refresh_sources:
                    client = _spotify_client(task)
                    reader = self._full_reader()
                    for number, playlist in enumerate(playlists, start=1):
                        if task.should_stop():
                            return None
                        task.progress.emit(0, 0, f"Checking {playlist.name} ({number}/{len(playlists)})…")
                        report = refresh_playlist(library, playlist, client, reader)
                        if report.error:
                            task.say(f"{playlist.name}: couldn't read it: {report.error}")
                        else:
                            change = []
                            if report.added:
                                change.append(f"{len(report.added)} new")
                            if report.removed:
                                change.append(f"{len(report.removed)} removed")
                            task.say(f"{playlist.name}: {report.total} songs" + (f" ({', '.join(change)})" if change else ", no changes"))
                            for title in report.removed[:20]:
                                task.say(f"    − {title}")
                        task.changed.emit()
                if chosen_root is not None:  # songs kept only on another iPod that this one lacks
                    from synclassic import destinations
                    from synclassic.ipod.device import find_ipods

                    ipod = next((i for i in find_ipods() if i.root == chosen_root), None)
                    again = destinations.reclaim_for(library, ipod) if ipod is not None else 0
                    if again:
                        task.say(f"{again} songs kept only on another iPod are downloaded again for this one.")
                result = _download(library, task, playlists, retry_failed)
                if load_settings().music_videos and not task.should_stop():
                    _get_videos(library, task, playlists)
                finalize(library)
                return result
            finally:
                library.close()

        def finished(result):
            stopped = isinstance(result, dict) and result.get("summary", "").startswith("Stopped")
            if after is not None and not stopped and result is not None:
                QTimer.singleShot(0, after)  # once this job is fully finished
            elif after is None and not stopped and result is not None:
                QTimer.singleShot(0, lambda: self._send_new_songs_to_ipod(playlist_ids))

        self._run_job("Updating…", work, finished)

    RETRY_AFTER_MS = 3 * 60 * 1000  # first wait before trying failed downloads again; doubles each time
    RETRY_TIMES = 3  # after this many tries by itself a song stays in Needs Attention for you

    def _check_failed_retries(self) -> None:
        """When a job ends (or the app opens): songs that failed for something that may pass (the network,
        YouTube asking to wait) are tried again by themselves a little later, so Needs Attention can empty
        itself. Songs YouTube no longer has are left for you."""
        failed = [item for item in self.library.tracks_in_playlists() if item.status == "failed"]
        if self._retried_ids:  # the retry job just finished: count the ones that failed again
            for item in failed:
                if item.id in self._retried_ids:
                    self._retry_attempts[item.id] = self._retry_attempts.get(item.id, 0) + 1
            self._retried_ids = set()
        failed_ids = {item.id for item in failed}
        self._retry_attempts = {key: count for key, count in self._retry_attempts.items() if key in failed_ids}
        due = [item for item in failed if self._worth_retrying(item)
               and self._retry_attempts.get(item.id, 0) < self.RETRY_TIMES]
        if not due or self.job is not None:
            return
        tries = min(self._retry_attempts.get(item.id, 0) for item in due)
        self._retry_timer.start(self.RETRY_AFTER_MS * (2 ** tries))  # 3, 6, 12 minutes

    @staticmethod
    def _worth_retrying(item) -> bool:
        error = (item.error or "").lower()
        return not any(settled in error for settled in (
            "isn't available on youtube", "unavailable", "private", "removed", "copyright"))

    def _retry_failed_now(self) -> None:
        if self.job is not None:
            self._retry_timer.start(60_000)  # busy: look again in a minute
            return
        due = [item for item in self.library.tracks_in_playlists()
               if item.status == "failed" and self._worth_retrying(item)
               and self._retry_attempts.get(item.id, 0) < self.RETRY_TIMES]
        if not due:
            return
        for item in due:
            self.library.update_track(item.id, status="pending", error=None)
        self._retried_ids = {item.id for item in due}
        self.say(f"Trying {len(due)} failed song{'s' if len(due) != 1 else ''} again…")
        self.start_update(None, refresh_sources=False)

    def _full_reader(self):
        from synclassic.sources.full_reader import available

        if load_settings().full_playlist_reader and available():
            return self.reader_bridge.read
        return None

    def _run_job(self, text: str, work, on_done=None, verb: str = "Downloading", on_failed=None) -> None:
        """`on_failed(error)`: shows the error itself (instead of the general "Something went wrong")."""
        self._progress_verb = verb
        self._set_busy(text)

        def failed(error: str) -> None:
            if on_failed is None:
                self._job_failed(error)
                return
            self.say(f"Error: {error}")
            self._set_idle(f"Something went wrong: {error}")
            on_failed(error)

        self.job = run_in_background(self, work, lambda result: self._job_finished(result, on_done), failed)
        self.job.task.message.connect(self.say)
        self.job.task.progress.connect(self._progress)
        self.job.task.changed.connect(self.schedule_refresh)

    def stop_job(self) -> None:
        if self.job is not None:
            self.job.task.stop()
            self.status_label.setText("Stopping after the current song…")
            self.stop_action.setEnabled(False)

    def _set_busy(self, text: str) -> None:
        self.lcd.hide_now_playing()
        self.status_label.setText(text)
        self.lcd.secondary.setText("")
        self.progress.setRange(0, 0)
        self.progress.show()
        for action in (self.update_action, self.add_action, self.sync_action, self.update_sync_action,
                       self.podcasts_update_action):
            action.setEnabled(False)
        self.update_one.setEnabled(False)
        self.update_sync_one.setEnabled(False)
        self.stop_action.setEnabled(True)

    def _set_idle(self, text: str) -> None:
        self.job = None
        self.progress.hide()
        self.status_label.setText(text)
        for action in (self.update_action, self.add_action, self.sync_action, self.update_sync_action,
                       self.podcasts_update_action):
            action.setEnabled(True)
        self.update_one.setEnabled(True)
        self.update_sync_one.setEnabled(True)
        self.stop_action.setEnabled(False)
        self.refresh()
        self._check_failed_retries()

    def _progress(self, number: int, total: int, text: str) -> None:
        if total <= 0:
            self.progress.setRange(0, 0)
            self.status_label.setText(text)
            self.lcd.secondary.setText("")
            return
        verb = getattr(self, "_progress_verb", "Downloading")
        self.progress.setRange(0, total)
        self.progress.setValue(min(number - 1, total))
        if number <= total:
            self.status_label.setText(text)
            self.lcd.secondary.setText(f"{verb} {number} of {total}")
        else:
            self.status_label.setText("Finishing…")
            self.lcd.secondary.setText("")

    def _job_finished(self, result, on_done) -> None:
        summary = "Done."
        if isinstance(result, dict):
            summary = result.get("summary", summary)
        if on_done:
            on_done(result)
        self._set_idle(summary)

    def _job_failed(self, error: str) -> None:
        """A task stopped with an error: say it in plain words, with a way to report it."""
        self.say(f"Error: {error}")
        self._set_idle(f"Something went wrong: {error}")
        box = QMessageBox(QMessageBox.Icon.Warning, "Something went wrong", error, parent=self)
        box.setInformativeText("If this keeps happening, Report a Problem gathers the details (without passwords "
                               "or keys) so someone can help.")
        report = box.addButton("Report a Problem…", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.finished.connect(lambda *_: box.clickedButton() is report and self.report_problem())
        box.open()  # doesn't block: the window stays usable

    def report_problem(self) -> None:
        from synclassic.gui.report_dialog import ReportDialog

        ReportDialog(self.log.toPlainText(), self).exec()

    def say(self, text: str) -> None:
        self.log.appendPlainText(text)

    # --- remembering the window -----------------------------------------------------------------

    def _match_song_columns(self, changed: SongTable, column: int, width: int) -> None:
        """The iPod's song lists (Music, an album's songs, an artist's, a genre's) share column widths."""
        if changed.horizontalHeader().sectionResizeMode(column) != QHeaderView.ResizeMode.Interactive:
            return
        for table in self._ipod_tables():
            header = table.horizontalHeader()
            if table is not changed and header.sectionSize(column) != width:
                header.resizeSection(column, width)

    def _window_settings(self) -> QSettings:
        return QSettings(str(app_dir() / "window.ini"), QSettings.Format.IniFormat)

    def _restore_window(self) -> None:
        """Open the window as it was left: size and place, sidebar width, activity log height, columns."""
        saved = self._window_settings()
        geometry = saved.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        body = saved.value("body")
        if body is not None:
            self.body_split.restoreState(body)
        log_height = int(saved.value("log_height", 0) or 0)
        if log_height > 0:
            self.log_split.setSizes([max(200, self.log_split.height() - log_height), log_height])
        library_columns = saved.value("library_columns_8")  # 8 columns since Rating
        if library_columns is not None:
            self.table.header().restoreState(library_columns)
        song_columns = saved.value("song_columns_2")  # since the wider Rating column
        if song_columns is not None:
            for table in self._ipod_tables():
                table.horizontalHeader().restoreState(song_columns)

    def _save_window(self) -> None:
        saved = self._window_settings()
        saved.setValue("geometry", self.saveGeometry())
        saved.setValue("body", self.body_split.saveState())
        if self.log.isVisible():
            saved.setValue("log_height", self.log.height())
        saved.setValue("library_columns_8", self.table.header().saveState())
        saved.setValue("song_columns_2", self.ipod_songs.horizontalHeader().saveState())
        saved.sync()

    def closeEvent(self, event) -> None:
        if self.job is not None:
            answer = QMessageBox.question(self, "Quit Synclassic", "Downloads are still running. Stop them and quit?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.job.task.stop()
            self.job.wait(15000)
        self._save_window()
        self._ipod_timer.stop()
        self._refresh_timer.stop()
        self.player.stop()
        if self.mini_player is not None:
            self.mini_player.close()
        if self.menu_bar_player is not None:
            self.menu_bar_player.hide()
        self.library.close()
        event.accept()


def _update_podcasts(library: Library, task: Task, podcast_ids: list[int] | None = None) -> str:
    """Refresh feeds and download the episodes each show keeps. Returns a one-line summary."""
    from synclassic.podcasts.store import Podcasts

    store = Podcasts(library)
    if not store.podcasts():
        return "No podcasts yet."

    def progress(number, total, text):
        task.progress.emit(number, total, text)
        task.changed.emit()

    task.progress.emit(0, 0, "Checking podcasts…")
    new, downloaded = store.update_all(load_settings().music_path, task.say, should_stop=task.should_stop,
                                       progress=progress, only=podcast_ids)
    task.changed.emit()
    summary = (f"Podcasts: {new} new episode{'s' if new != 1 else ''}, {downloaded} downloaded."
               if new or downloaded else "Podcasts are up to date.")
    task.say(summary)
    return summary


def _get_videos(library: Library, task: Task, playlists: list[LibraryPlaylist]) -> None:
    from synclassic.videos import Videos

    items = {item.id: item for playlist in playlists for item in library.playlist_tracks(playlist)}
    report = Videos(library).update(load_settings(), say=task.say, progress=task.progress.emit,
                                    should_stop=task.should_stop, items=list(items.values()))
    if report.found or report.failed:
        task.say(f"Music videos: {report.found} new" + (f", {report.failed} failed" if report.failed else ""))


def _spotify_client(task: Task) -> SpotifyClient | None:
    try:
        return SpotifyClient.from_saved_login()
    except spotify_auth.SpotifyAuthError as error:
        task.say(f"Spotify: {error} Continuing without login.")
        return None


def _download(library: Library, task: Task, playlists: list[LibraryPlaylist], retry_failed: bool) -> dict:
    settings = load_settings()

    def progress(number, total, item):
        task.progress.emit(number, total, item.track.display())
        task.changed.emit()

    from synclassic.update import keys_on_connected_ipod

    report = download_missing(
        library, settings, task.say, retry_failed=retry_failed, only=playlists,
        progress=progress, should_stop=task.should_stop, skip_keys=keys_on_connected_ipod(library, settings),
    )
    parts = []
    if report.on_ipod:
        task.say(f"{report.on_ipod} songs weren't downloaded: they're already on your iPod.")
    if report.downloaded:
        parts.append(f"{report.downloaded} downloaded")
    if report.review:
        parts.append(f"{report.review} to check")
    if report.unmatched:
        parts.append(f"{report.unmatched} not found")
    if report.failed:
        parts.append(f"{report.failed} failed")
    if report.stopped_early:
        task.say(report.stopped_early)
    summary = ("Done: " + ", ".join(parts) + ".") if parts else "Everything is up to date."
    if report.stopped_early:
        summary = report.stopped_early.splitlines()[0]
    if report.review or report.unmatched or report.failed:
        summary += "  See “Needs attention”."
    task.say(summary)
    return {"summary": summary}
