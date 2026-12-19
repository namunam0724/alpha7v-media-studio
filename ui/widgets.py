"""Custom Qt widgets for Alpha 7V Media Manager."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


COLOR_LABEL_MAP = {
    "red": "#ef4444",
    "yellow": "#eab308",
    "green": "#22c55e",
    "blue": "#3b82f6",
    "purple": "#a855f7",
}


class MediaCard(QFrame):
    """Lightroom-style thumbnail card for Grid View."""

    clicked = Signal(int)
    double_clicked = Signal(int)
    rating_changed = Signal(int, int)

    def __init__(self, item: dict[str, Any], thumb_size: int = 200, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.item = item
        self.item_id = int(item["id"])
        self.thumb_size = thumb_size
        self._selected = False

        self.setObjectName("MediaCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(thumb_size + 20, thumb_size + 78)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(5)

        # Thumbnail container
        self.thumb_label = QLabel()
        self.thumb_label.setFixedSize(thumb_size, thumb_size)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setStyleSheet("background-color: #111114; border-radius: 4px;")
        self._load_pixmap()
        layout.addWidget(self.thumb_label)

        # Top overlay badges (Media ext + Flag)
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        badge_row.setSpacing(4)

        ext_text = item["file_ext"].upper().lstrip(".")
        if item["media_type"] == "video":
            dur = item.get("duration_sec", 0.0)
            mins, secs = divmod(int(dur), 60)
            ext_text = f"▶ {ext_text} {mins}:{secs:02d}" if dur > 0 else f"▶ {ext_text}"
            badge_bg = "#1d4ed8"
        elif ext_text == "ARW":
            badge_bg = "#b45309"
        else:
            badge_bg = "#3f3f46"

        ext_badge = QLabel(ext_text)
        ext_badge.setStyleSheet(
            f"background-color: {badge_bg}; color: #f4f4f5; font-size: 10px; "
            "font-weight: bold; padding: 1px 5px; border-radius: 3px;"
        )
        badge_row.addWidget(ext_badge)

        flag = int(item.get("flag", 0))
        if flag == 1:
            flag_lbl = QLabel("採用")
            flag_lbl.setStyleSheet(
                "background-color: #166534; color: #dcfce7; font-size: 10px; "
                "font-weight: bold; padding: 1px 5px; border-radius: 3px;"
            )
            badge_row.addWidget(flag_lbl)
        elif flag == -1:
            flag_lbl = QLabel("除外")
            flag_lbl.setStyleSheet(
                "background-color: #7f1d1d; color: #fee2e2; font-size: 10px; "
                "font-weight: bold; padding: 1px 5px; border-radius: 3px;"
            )
            badge_row.addWidget(flag_lbl)

        color_label = item.get("color_label", "")
        if color_label in COLOR_LABEL_MAP:
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {COLOR_LABEL_MAP[color_label]}; font-size: 12px;")
            badge_row.addWidget(dot)

        badge_row.addStretch()
        layout.addLayout(badge_row)

        # Filename & time
        name_lbl = QLabel(item["file_name"])
        name_lbl.setStyleSheet("color: #e4e4e7; font-size: 11px; font-weight: 600;")
        name_lbl.setToolTip(item["file_path"])
        layout.addWidget(name_lbl)

        # Rating row
        star_row = QHBoxLayout()
        star_row.setContentsMargins(0, 0, 0, 0)
        star_row.setSpacing(1)
        rating = int(item.get("rating", 0))
        for s in range(1, 6):
            btn = QPushButton("★" if s <= rating else "☆")
            btn.setFixedSize(16, 16)
            btn.setFlat(True)
            color = "#f59e0b" if s <= rating else "#52525b"
            btn.setStyleSheet(f"color: {color}; font-size: 12px; border: none; padding: 0;")
            btn.clicked.connect(lambda _checked=False, val=s: self._on_star_click(val))
            star_row.addWidget(btn)
        star_row.addStretch()

        time_lbl = QLabel(item["shoot_datetime"][11:16])
        time_lbl.setStyleSheet("color: #a1a1aa; font-size: 10px;")
        star_row.addWidget(time_lbl)
        layout.addLayout(star_row)

        self._apply_style()

    def _load_pixmap(self) -> None:
        thumb = self.item.get("thumb_path", "")
        if thumb and Path(thumb).exists():
            pix = QPixmap(thumb)
            if not pix.isNull():
                scaled = pix.scaled(
                    self.thumb_size,
                    self.thumb_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.thumb_label.setPixmap(scaled)
                return
        self.thumb_label.setText(self.item["file_ext"].upper().lstrip("."))
        self.thumb_label.setStyleSheet(
            "background-color: #111114; color: #71717a; font-size: 18px; "
            "font-weight: bold; border-radius: 4px;"
        )

    def _on_star_click(self, val: int) -> None:
        current = int(self.item.get("rating", 0))
        new_val = 0 if current == val else val
        self.rating_changed.emit(self.item_id, new_val)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._apply_style()

    def _apply_style(self) -> None:
        flag = int(self.item.get("flag", 0))
        opacity_note = ""
        if flag == -1 and not self._selected:
            border = "1px solid #3f3f46"
            bg = "#1c1c20"
        elif self._selected:
            border = "2px solid #3b82f6"
            bg = "#27272f"
        else:
            border = "1px solid #2e2e36"
            bg = "#202026"
        self.setStyleSheet(
            f"#MediaCard {{ background-color: {bg}; border: {border}; border-radius: 6px; {opacity_note} }}"
            "#MediaCard:hover { border: 1px solid #52525b; }"
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.item_id)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.item_id)
        super().mouseDoubleClickEvent(event)
