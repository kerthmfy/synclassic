"""The welcome walkthrough: the first time Synclassic opens, and again from Help → Show Welcome
Walkthrough… (three short pages, skippable).

1. What you need — your iPod, its 30-pin to USB-A cable, and on newer MacBooks a USB-C adapter that
   carries data (some only charge). It also says if ffmpeg and deno are missing.
2. Plug in your iPod — Synclassic watches for it; if it doesn't show up, a panel lists the things to
   try (another port or adapter, charge it, restart it) with Check Again and Continue without iPod.
3. Where your music comes from — one search box (Find Music) or a playlist link to paste next.

It doesn't ask about the folder, file format or look: they already have good defaults, and Settings
has them whenever someone wants to change one. People who already use Synclassic don't see it.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from synclassic.config import load_settings, save_settings

BREW = "brew install ffmpeg deno"


def should_show(library) -> bool:
    """Only the very first time (and not for people who already have playlists)."""
    settings = load_settings()
    if settings.setup_done:
        return False
    if library.playlists():
        settings.setup_done = True
        save_settings(settings)
        return False
    return True


def _page(title: str, text: str) -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    layout = QVBoxLayout(page)
    heading = QLabel(title)
    font = heading.font()
    font.setPixelSize(20)
    font.setBold(True)
    heading.setFont(font)
    layout.addWidget(heading)
    body = QLabel(text)
    body.setWordWrap(True)
    body.setTextFormat(Qt.TextFormat.RichText)
    layout.addWidget(body)
    return page, layout


class SetupAssistant(QDialog):
    WAIT_SECONDS = 20  # how long to watch for the iPod before showing the things to try
    POLL_MS = 1000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Synclassic")
        self.setMinimumSize(600, 440)
        self.open_search = ""  # what to look up in Find Music once the walkthrough closes
        self.open_link = ""  # a playlist link to have ready in Add Playlists
        outer = QVBoxLayout(self)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self._found_ipod = None
        self._wait_started = 0.0

        # --- what you need ---
        page, layout = _page(
            "Your iPod, on your Mac",
            "No iTunes, no old Mac needed. Synclassic puts your playlists on your iPod from the Mac you have now."
            "<br><br><b>What you need</b><br>"
            "• Your iPod: 5th / 5.5th generation (Video) or iPod classic<br>"
            "• Its cable: 30-pin to USB-A<br>"
            "• On a newer MacBook: a USB-C adapter that carries data. Some only charge — the iPod won't appear "
            "through those.<br><br>"
            "You'll plug it in on the next page.")
        self.tools_note = QLabel()
        self.tools_note.setWordWrap(True)
        self.tools_note.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.tools_note)
        layout.addStretch(1)
        self.pages.addWidget(page)

        # --- plug in your iPod ---
        page, layout = _page("Plug in your iPod",
                             "Connect it with its cable and give it a few seconds. Synclassic is watching for it.")
        self.ipod_status = QLabel("Waiting for your iPod…")
        status_font = self.ipod_status.font()
        status_font.setPixelSize(16)
        status_font.setBold(True)
        self.ipod_status.setFont(status_font)
        layout.addWidget(self.ipod_status)
        self.ipod_help = QWidget()
        help_layout = QVBoxLayout(self.ipod_help)
        help_layout.setContentsMargins(0, 0, 0, 0)
        help_text = QLabel(
            "<b>Still not showing up?</b><br>"
            "• Try another USB port, or a USB-C adapter that carries data (some only charge).<br>"
            "• Let the iPod charge for 15 minutes, then check again.<br>"
            "• Restart it: hold Menu and Select (the centre button) for about 6 seconds.<br>"
            "• A Rockbox iPod, or one with a damaged database, can be looked at with Check iPod once you're in.")
        help_text.setWordWrap(True)
        help_text.setTextFormat(Qt.TextFormat.RichText)
        help_layout.addWidget(help_text)
        help_buttons = QHBoxLayout()
        self.check_again_button = QPushButton("Check Again")
        self.check_again_button.clicked.connect(self._start_waiting)
        self.without_ipod_button = QPushButton("Continue without iPod")
        self.without_ipod_button.clicked.connect(lambda: self._go(1))
        help_buttons.addWidget(self.check_again_button)
        help_buttons.addWidget(self.without_ipod_button)
        help_buttons.addStretch(1)
        help_layout.addLayout(help_buttons)
        self.ipod_help.hide()
        layout.addWidget(self.ipod_help)
        layout.addStretch(1)
        self.pages.addWidget(page)

        # --- where your music comes from ---
        page, layout = _page(
            "Where your music comes from",
            "Search for a song or artist, or paste a playlist link — Synclassic fetches the songs and puts them "
            "on your iPod. Both are always there afterwards: Find Music in the sidebar, and + Add playlists.")
        layout.addWidget(QLabel("Find a song or artist"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("e.g. IV OF SPADES")
        layout.addWidget(self.search)
        layout.addSpacing(10)
        layout.addWidget(QLabel("Or paste a playlist link (Spotify, YouTube Music or SoundCloud)"))
        self.link = QLineEdit()
        self.link.setPlaceholderText("https://open.spotify.com/playlist/…")
        layout.addWidget(self.link)
        defaults = QLabel("That's it. The music folder, file format and look have good defaults — Settings has "
                          "them if you ever want to change one.")
        defaults.setWordWrap(True)
        defaults.setStyleSheet("color: palette(placeholder-text);")
        layout.addSpacing(10)
        layout.addWidget(defaults)
        layout.addStretch(1)
        self.pages.addWidget(page)

        buttons = QHBoxLayout()
        self.back = QPushButton("Go Back")
        self.back.clicked.connect(lambda: self._go(-1))
        self.skip = QPushButton("Skip")
        self.skip.setToolTip("Skip the walkthrough — Help → Show Welcome Walkthrough… brings it back")
        self.skip.clicked.connect(self._skip)
        self.next = QPushButton("Continue")
        self.next.setDefault(True)
        self.next.clicked.connect(lambda: self._go(1))
        buttons.addWidget(self.back)
        buttons.addWidget(self.skip)
        buttons.addStretch(1)
        buttons.addWidget(self.next)
        outer.addLayout(buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._poll_ipod)

        self._check_tools()
        self._go(0)

    # --- pages ---------------------------------------------------------------------------------

    def _go(self, step: int) -> None:
        index = self.pages.currentIndex() + step
        if index >= self.pages.count():
            self._finish()
            return
        index = max(0, index)
        self.pages.setCurrentIndex(index)
        self.back.setVisible(index > 0)
        self.next.setText("Start Using Synclassic" if index == self.pages.count() - 1 else "Continue")
        if index == 1:
            self._start_waiting()
        else:
            self._timer.stop()

    def _finish(self, keep_fields: bool = True) -> None:
        self._timer.stop()
        settings = load_settings()
        settings.setup_done = True
        save_settings(settings)
        if keep_fields:
            self.open_search = self.search.text().strip()
            self.open_link = self.link.text().strip()
        self.accept()

    def _skip(self) -> None:
        self._finish(keep_fields=False)

    def done(self, result: int) -> None:
        self._timer.stop()
        super().done(result)

    # --- the iPod page -------------------------------------------------------------------------

    def _start_waiting(self) -> None:
        self._wait_started = time.monotonic()
        self.ipod_help.hide()
        if self._found_ipod is None:
            self.ipod_status.setText("Waiting for your iPod…")
            self._timer.start()

    def _poll_ipod(self) -> None:
        if self.pages.currentIndex() != 1:
            self._timer.stop()
            return
        from synclassic.ipod.device import find_ipods

        try:
            ipods = find_ipods()
        except OSError:
            ipods = []
        if ipods:
            self._found_ipod = ipods[0]
            self._timer.stop()
            self.ipod_help.hide()
            self.ipod_status.setText(f"Found “{self._found_ipod.name}” ✓ — Synclassic can see it.")
            return
        if self._found_ipod is None and time.monotonic() - self._wait_started >= self.WAIT_SECONDS:
            self.ipod_status.setText("No iPod yet.")
            self.ipod_help.show()

    # --- tools ---------------------------------------------------------------------------------

    def _check_tools(self) -> None:
        import shutil

        from synclassic import tools

        tools.add_to_path()
        if all(shutil.which(name) for name in ("ffmpeg", "deno")):
            return  # the app usually brings them; nothing to say
        self.tools_note.setText(
            "To download music, Synclassic also needs <b>ffmpeg</b> and <b>deno</b>. In Terminal run "
            f"<code>{BREW}</code> (Homebrew: brew.sh) — the downloaded app already has both inside.")

    # --- after the walkthrough -------------------------------------------------------------------

    def follow_up(self, window) -> None:
        """Take them where they said their music comes from: a playlist link or a Find Music search."""
        if self.open_link:
            window.add_playlists(prefill=self.open_link)
        elif self.open_search:
            window.start_find_music(self.open_search)
