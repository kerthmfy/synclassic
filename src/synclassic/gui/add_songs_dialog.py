"""Add Songs: songs you have (on your Mac or an external drive) into a playlist, without copying.

Shows each song with what the library already has of it, and lets you choose per song: add your
file, use it for a song still waiting to download, use the one already in Synclassic, or leave it
out. Names, artists and albums can be changed here (kept in the library, never written into your
files). The playlist can be one you have or a new one.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from synclassic import own_songs

CHOICE_TEXT = {
    own_songs.ADD: "Add your file",
    own_songs.USE: "Use your file for it",
    own_songs.EXISTING: "Use the one in Synclassic",
    own_songs.SKIP: "Leave it out",
}
EDITABLE = {0: "title", 1: "artist", 2: "album"}
NEW_PLAYLIST = "new"


def _note(song: own_songs.NewSong) -> str:
    if song.already is not None:
        return "This file is already in Synclassic"
    match = song.match
    if match is None:
        return ""
    if match.status == "pending":
        return "Waiting to download"
    if match.status in ("unmatched", "failed"):
        return "Not found on YouTube"
    return "Already in Synclassic"


def _time(ms: int | None) -> str:
    if not ms:
        return ""
    seconds = round(ms / 1000)
    return f"{seconds // 60}:{seconds % 60:02d}"


class AddSongsDialog(QDialog):
    def __init__(self, songs: list[own_songs.NewSong], playlists: list, current_id: int | None = None, parent=None):
        super().__init__(parent)
        self.songs = songs
        self.setWindowTitle("Add Songs")
        self.setMinimumSize(760, 420)
        layout = QVBoxLayout(self)
        intro = QLabel("Your files stay where they are: nothing is copied, downloaded or changed. Songs Synclassic "
                       "already has are marked, so nothing ends up twice. Double-click a name, artist or album to "
                       "change it.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(["Name", "Artist", "Album", "Time", "In Synclassic", "What to Do"])
        self.list.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.list.itemDoubleClicked.connect(self._edit)
        self.boxes: list[QComboBox] = []
        self.rows: list[QTreeWidgetItem] = []
        for song in songs:
            track = song.track
            row = QTreeWidgetItem([track.title, ", ".join(track.artists), track.album, _time(track.duration_ms),
                                   _note(song), ""])
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsEditable)
            row.setToolTip(0, track.local_path or "")
            if song.match is not None:
                row.setToolTip(4, f"{song.match.track.display()} ({_time(song.match.track.duration_ms)})")
            self.list.addTopLevelItem(row)
            box = QComboBox()
            for choice in song.choices():
                box.addItem(CHOICE_TEXT[choice], choice)
            box.currentIndexChanged.connect(self._count)
            self.list.setItemWidget(row, 5, box)
            self.boxes.append(box)
            self.rows.append(row)
        for column in range(5):
            self.list.resizeColumnToContents(column)
        layout.addWidget(self.list, 1)

        where = QHBoxLayout()
        where.addWidget(QLabel("Add to:"))
        self.playlist = QComboBox()
        for playlist in playlists:
            self.playlist.addItem(playlist.name, playlist)
        self.playlist.addItem("New Playlist…", NEW_PLAYLIST)
        index = next((n for n, p in enumerate(playlists) if p.id == current_id), len(playlists))
        self.playlist.setCurrentIndex(index)
        self.playlist.currentIndexChanged.connect(self._count)
        where.addWidget(self.playlist, 1)
        self.name = QLineEdit("My Songs")
        self.name.setPlaceholderText("Name of the new playlist")
        self.name.textChanged.connect(self._count)
        where.addWidget(self.name, 1)
        layout.addLayout(where)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._count()

    def _edit(self, row: QTreeWidgetItem, column: int) -> None:
        if column in EDITABLE:
            self.list.editItem(row, column)

    def _count(self) -> None:
        new = self.playlist.currentData() == NEW_PLAYLIST
        self.name.setVisible(new)
        going = sum(1 for c in self.choices() if c != own_songs.SKIP)
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(f"Add {going} Song{'s' if going != 1 else ''}")
        ok.setEnabled(going > 0 and (not new or bool(self.name.text().strip())))

    def choices(self) -> list[str]:
        return [box.currentData() for box in self.boxes]

    def changes(self) -> list[dict]:
        """Per song, only the details you changed."""
        result = []
        for song, row in zip(self.songs, self.rows):
            was = {"title": song.track.title, "artist": ", ".join(song.track.artists), "album": song.track.album}
            result.append({field: row.text(column).strip() for column, field in EDITABLE.items()
                           if row.text(column).strip() != was[field]})
        return result

    def target(self):
        """The playlist chosen, or the name for a new one (a str)."""
        chosen = self.playlist.currentData()
        return self.name.text().strip() if chosen == NEW_PLAYLIST else chosen
