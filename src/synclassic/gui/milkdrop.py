"""MilkDrop in the visualizer: Winamp's classic visualizer presets, drawn by butterchurn in a web view.

The page (resources/milkdrop/index.html) only draws. The song plays in Synclassic's own player as
always; this sends the page the sound wave at the playing position (decoded once, spectrum.Wave)
about 30 times a second. The web view is made the first time MilkDrop is shown, and stops drawing
while it's hidden. Without WebGL 2 the page says so, and the visualizer goes back to the bars.

Keys in the visualizer: →, N or Space next preset, ← or P the one before, L stay on this one,
F or a double-click full screen (Esc leaves it). Presets change instantly, with no crossfade; the
song name and artist animate in and blend away, while the preset name sits below.
"""

from __future__ import annotations

import base64
import json
import pathlib

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtWidgets import QStackedLayout, QWidget

from synclassic.gui.workers import page_reply

PAGE = pathlib.Path(__file__).parent / "resources" / "milkdrop" / "index.html"
CLOSE_AFTER_MS = 30_000  # how long it stays ready after the visualizer is closed


class MilkdropView(QWidget):
    unsupported = Signal(str)  # the page can't draw here (no WebGL 2): the reason

    def __init__(self, clock, parent=None):
        super().__init__(parent)
        self.clock = clock
        self.wave = None
        self.view = None
        self.page = None
        self.ready = False
        self.title = ""  # kept so a fresh page can show the song name again
        self._layout = QStackedLayout(self)
        self._full_screen = None
        # Hidden for a while: close the web page, which frees its helper processes (about 150 MB).
        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.setInterval(CLOSE_AFTER_MS)
        self._close_timer.timeout.connect(self._close_page)

    # --- the web page ---------------------------------------------------------------------------

    def start(self) -> None:
        """Show it: make the page the first time, and let it draw."""
        self._close_timer.stop()
        if self.view is None:
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView

            # Its own off-the-record profile, owned by the page so Qt deletes the page first.
            profile = QWebEngineProfile()
            self.page = QWebEnginePage(profile, self)
            profile.setParent(self.page)
            settings = self.page.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
            self.page.fullScreenRequested.connect(self._full_screen_requested)
            self.page.loadFinished.connect(self._loaded)
            self.view = QWebEngineView(self)
            self.view.setPage(self.page)
            self._layout.addWidget(self.view)
            self.page.load(QUrl.fromLocalFile(str(PAGE)))
        elif self.ready:
            self.page.runJavaScript("pause(false)")

    def stop(self) -> None:
        """Hidden: stop drawing (and leave full screen); the page closes if it stays hidden."""
        if self.ready:
            self.page.runJavaScript("pause(true)")
        if self._full_screen is not None:
            self.page.triggerAction(self.page.WebAction.ExitFullScreen)
        if self.view is not None:
            self._close_timer.start()

    def _close_page(self) -> None:
        """Free the web page and the song's sound; start() makes them again."""
        if self.view is None or self._full_screen is not None:
            return
        self.ready = False
        self._layout.removeWidget(self.view)
        self.view.deleteLater()
        self.page.deleteLater()  # its profile goes with it (the page owns it)
        self.view = self.page = None
        self.wave = None

    def _loaded(self, ok: bool) -> None:
        if not ok:
            self.unsupported.emit("The MilkDrop page didn't load.")
            return
        # The page sets up a moment after it's loaded; ask how it went.
        QTimer.singleShot(300, lambda: self.page.runJavaScript("window.milkdropStatus", 0, page_reply(self._status)))

    def _status(self, status) -> None:
        if status == "ok":
            self.ready = True
            self.page.runJavaScript("pause(false)")
            self._send_title()
            self.view.setFocus()
        elif status == "loading":
            QTimer.singleShot(300, lambda: self.page.runJavaScript("window.milkdropStatus", 0, page_reply(self._status)))
        else:
            self.unsupported.emit("MilkDrop needs WebGL 2, which isn't available here.")

    # --- the song -------------------------------------------------------------------------------

    def set_song(self, title: str, artist: str) -> None:
        self.title = " - ".join(part for part in (artist, title) if part)
        self._send_title()

    def _send_title(self) -> None:
        if self.ready and self.title:
            self.page.runJavaScript(f"song({json.dumps(self.title)})")

    def set_wave(self, wave) -> None:
        self.wave = wave

    def tick(self) -> None:
        """Send the sound at the playing position (silence when paused or before the song is read)."""
        if not self.ready:
            return
        if self.wave is not None and self.clock.playing:
            window = self.wave.window(self.clock.now())
        else:
            window = b"\x80" * 1024
        self.page.runJavaScript(f"feed('{base64.b64encode(window).decode()}')")

    # --- full screen ----------------------------------------------------------------------------

    def _full_screen_requested(self, request) -> None:
        request.accept()
        if request.toggleOn():
            self._full_screen = QWidget()
            holder = QStackedLayout(self._full_screen)
            self._layout.removeWidget(self.view)
            holder.addWidget(self.view)
            self._full_screen.showFullScreen()
        elif self._full_screen is not None:
            self._full_screen.layout().removeWidget(self.view)
            self.view.setParent(self)
            self._layout.addWidget(self.view)
            self._full_screen.deleteLater()
            self._full_screen = None
        self.view.setFocus()
