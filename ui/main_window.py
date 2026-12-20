"""Main application window for Alpha 7V Media Manager (Lightroom / PlayMemories Home style)."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.database import CatalogDatabase
from core.importer import scan_source_folder
from core.media_utils import generate_thumbnail, load_preview_image
from ui.import_dialog import ImportDialog
from ui.widgets import COLOR_LABEL_MAP, MediaCard



PAGE_SIZE = 120


class FolderLoadWorker(QThread):
    progress = Signal(int, int, str)
    finished_load = Signal(int, int, int)

    def __init__(self, folder_path: Path, db: CatalogDatabase) -> None:
        super().__init__()
        self.folder_path = folder_path
        self.db = db
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        scanned = scan_source_folder(
            self.folder_path,
            self.db,
            progress_cb=lambda i, t, n: self.progress.emit(i, t, f"スキャン中: {n}"),
        )
        added = 0
        relinked = 0
        total = len(scanned)
        for idx, sf in enumerate(scanned, start=1):
            if self._cancelled:
                break
            self.progress.emit(idx, total, f"登録中 ({idx}/{total}): {sf.source_path.name}")
            final_path = str(sf.source_path)
            thumb_path = generate_thumbnail(sf.source_path)
            if self.db.relink_moved_item(
                sf.file_hash, sf.meta["file_size"], final_path, sf.source_path.name, thumb_path
            ):
                relinked += 1
                continue
            item_record = dict(sf.meta)
            item_record["file_path"] = final_path
            item_record["file_name"] = sf.source_path.name
            item_record["file_hash"] = sf.file_hash
            item_record["thumb_path"] = thumb_path
            self.db.add_media_item(item_record)
            added += 1
        self.finished_load.emit(added, relinked, total)


def _pil_to_qpixmap(pil_img) -> QPixmap:
    buf = io.BytesIO()
    if pil_img.mode not in ("RGB", "RGBA"):
        pil_img = pil_img.convert("RGB")
    pil_img.save(buf, format="PNG")
    qimg = QImage.fromData(buf.getvalue())
    return QPixmap.fromImage(qimg)


def _open_in_file_manager(file_path: Path) -> None:
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(file_path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(file_path)])
    else:
        subprocess.Popen(["xdg-open", str(file_path.parent)])


class MainWindow(QMainWindow):
    """3-pane Lightroom-inspired media organizer for Sony Alpha 7V."""

    def __init__(self, db: Optional[CatalogDatabase] = None) -> None:
        super().__init__()
        self.db = db or CatalogDatabase()
        self.current_items: list[dict[str, Any]] = []
        self.cards: dict[int, MediaCard] = {}
        self.selected_id: Optional[int] = None
        self.thumb_size: int = 190
        self.current_page: int = 0

        # Active filters
        self.filter_date_prefix: Optional[str] = None
        self.filter_folder_prefix: Optional[str] = None
        self.filter_media_type: Optional[str] = None
        self.filter_min_rating: int = 0
        self.filter_flag: Optional[int] = None
        self.filter_search: str = ""
        self.sort_by: str = "shoot_datetime DESC"

        self.setWindowTitle("α7V Media Studio — 写真・動画 撮影日管理ソフト")
        self.resize(1360, 840)
        self._apply_theme()
        self._build_ui()
        self._setup_shortcuts()
        self.refresh_all()

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background-color: #18181b; color: #f4f4f5; font-family: "Segoe UI", "Yu Gothic UI", "Hiragino Sans", sans-serif; }
            QSplitter::handle { background-color: #27272a; width: 2px; }
            QTreeWidget {
                background-color: #1e1e24; border: none; padding: 4px; font-size: 12px;
            }
            QTreeWidget::item { padding: 4px 2px; border-radius: 4px; }
            QTreeWidget::item:selected { background-color: #2563eb; color: white; }
            QLineEdit, QComboBox, QTextEdit {
                background-color: #27272a; color: #f4f4f5;
                border: 1px solid #3f3f46; border-radius: 4px; padding: 4px 6px;
            }
            QPushButton {
                background-color: #27272a; color: #e4e4e7;
                border: 1px solid #3f3f46; border-radius: 4px; padding: 5px 10px;
            }
            QPushButton:hover { background-color: #3f3f46; }
            QPushButton#ImportBtn {
                background-color: #2563eb; color: white; border: none; font-weight: bold; padding: 6px 14px;
            }
            QPushButton#ImportBtn:hover { background-color: #3b82f6; }
            QPushButton#DangerBtn { background-color: #7f1d1d; border: 1px solid #991b1b; color: #fecaca; }
            QPushButton#DangerBtn:hover { background-color: #991b1b; }
            QGroupBox {
                border: 1px solid #2e2e36; border-radius: 6px;
                margin-top: 10px; padding-top: 10px; font-weight: bold; color: #d4d4d8;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
            QScrollArea { border: none; background-color: #141418; }
            """
        )

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # --- Top Toolbar ---
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.import_btn = QPushButton("＋ 取り込み (SD / フォルダ)")
        self.import_btn.setObjectName("ImportBtn")
        self.import_btn.clicked.connect(self._open_import_dialog)
        toolbar.addWidget(self.import_btn)

        self.open_folder_view_btn = QPushButton("📁 フォルダを表示")
        self.open_folder_view_btn.setToolTip("指定したフォルダ内の写真・動画をその場で表示（移動後の再リンクにも対応）")
        self.open_folder_view_btn.clicked.connect(self._browse_and_show_folder)
        toolbar.addWidget(self.open_folder_view_btn)

        self.grid_mode_btn = QPushButton("グリッド (G)")
        self.grid_mode_btn.clicked.connect(lambda: self._set_view_mode(0))
        self.loupe_mode_btn = QPushButton("拡大 (E)")
        self.loupe_mode_btn.clicked.connect(lambda: self._set_view_mode(1))
        toolbar.addWidget(self.grid_mode_btn)
        toolbar.addWidget(self.loupe_mode_btn)

        toolbar.addWidget(QLabel("種類:"))
        self.type_combo = QComboBox()
        self.type_combo.addItem("すべて", None)
        self.type_combo.addItem("写真のみ", "photo")
        self.type_combo.addItem("動画のみ", "video")
        self.type_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.type_combo)

        toolbar.addWidget(QLabel("レーティング:"))
        self.rating_combo = QComboBox()
        self.rating_combo.addItem("すべて", 0)
        for r in range(1, 6):
            self.rating_combo.addItem(f"★{r} 以上", r)
        self.rating_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.rating_combo)

        toolbar.addWidget(QLabel("フラグ:"))
        self.flag_combo = QComboBox()
        self.flag_combo.addItem("すべて", None)
        self.flag_combo.addItem("採用 (P)", 1)
        self.flag_combo.addItem("未設定 (U)", 0)
        self.flag_combo.addItem("除外 (X)", -1)
        self.flag_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.flag_combo)

        toolbar.addWidget(QLabel("並び替え:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("撮影日時 (新しい順)", "shoot_datetime DESC")
        self.sort_combo.addItem("撮影日時 (古い順)", "shoot_datetime ASC")
        self.sort_combo.addItem("ファイル名 (昇順)", "file_name ASC")
        self.sort_combo.addItem("レーティング (高い順)", "rating DESC, shoot_datetime DESC")
        self.sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.sort_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("検索 (ファイル名, レンズ, タグ, メモ)...")
        self.search_edit.setMinimumWidth(180)
        self.search_edit.textChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.search_edit, 1)

        toolbar.addWidget(QLabel("サイズ:"))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(130, 280)
        self.size_slider.setValue(self.thumb_size)
        self.size_slider.setFixedWidth(90)
        self.size_slider.valueChanged.connect(self._on_thumb_size_changed)
        toolbar.addWidget(self.size_slider)

        root_layout.addLayout(toolbar)

        # --- Main 3-Pane Splitter ---
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Panel: Collections + Date Folder Tree
        left_panel = QWidget()
        left_panel.setMinimumWidth(220)
        left_panel.setMaximumWidth(320)
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        self.nav_tree = QTreeWidget()
        self.nav_tree.setHeaderLabel("カタログ / 撮影日フォルダ")
        self.nav_tree.itemClicked.connect(self._on_nav_clicked)
        left_lay.addWidget(self.nav_tree)

        self.stats_label = QLabel("登録数: 0 件")
        self.stats_label.setStyleSheet("color: #a1a1aa; font-size: 11px; padding: 4px;")
        left_lay.addWidget(self.stats_label)
        splitter.addWidget(left_panel)

        # Center Panel: Stacked Grid View + Loupe View
        self.center_stack = QStackedWidget()

        # Page 0: Grid View
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("background-color: #141418;")
        self.grid_layout = QGridLayout(self.grid_container)
        self.grid_layout.setSpacing(10)
        self.grid_layout.setContentsMargins(12, 12, 12, 12)
        self.grid_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll_area.setWidget(self.grid_container)

        grid_page_widget = QWidget()
        grid_page_lay = QVBoxLayout(grid_page_widget)
        grid_page_lay.setContentsMargins(0, 0, 0, 0)
        grid_page_lay.setSpacing(4)
        grid_page_lay.addWidget(self.scroll_area, 1)

        pager_bar = QHBoxLayout()
        pager_bar.setContentsMargins(10, 2, 10, 4)
        self.prev_page_btn = QPushButton("◀ 前のページ")
        self.prev_page_btn.clicked.connect(lambda: self._change_page(-1))
        self.page_info_lbl = QLabel("1 / 1")
        self.page_info_lbl.setStyleSheet("color: #a1a1aa; font-size: 11px;")
        self.next_page_btn = QPushButton("次のページ ▶")
        self.next_page_btn.clicked.connect(lambda: self._change_page(1))
        pager_bar.addStretch()
        pager_bar.addWidget(self.prev_page_btn)
        pager_bar.addWidget(self.page_info_lbl)
        pager_bar.addWidget(self.next_page_btn)
        pager_bar.addStretch()
        grid_page_lay.addLayout(pager_bar)

        self.center_stack.addWidget(grid_page_widget)

        # Page 1: Loupe View
        loupe_page = QWidget()
        loupe_page.setStyleSheet("background-color: #111114;")
        loupe_lay = QVBoxLayout(loupe_page)
        loupe_lay.setContentsMargins(12, 12, 12, 12)

        self.loupe_image_label = QLabel("メディアを選択してください")
        self.loupe_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.loupe_image_label.setStyleSheet("background-color: #09090b; border-radius: 6px;")
        loupe_lay.addWidget(self.loupe_image_label, 1)

        loupe_ctrl = QHBoxLayout()
        self.prev_btn = QPushButton("◀ 前へ")
        self.prev_btn.clicked.connect(lambda: self._step_selection(-1))
        self.play_video_btn = QPushButton("▶ 動画をプレーヤーで再生")
        self.play_video_btn.setObjectName("ImportBtn")
        self.play_video_btn.clicked.connect(self._play_selected_video)
        self.play_video_btn.setVisible(False)
        self.next_btn = QPushButton("次へ ▶")
        self.next_btn.clicked.connect(lambda: self._step_selection(1))
        self.back_grid_btn = QPushButton("グリッドに戻る (G)")
        self.back_grid_btn.clicked.connect(lambda: self._set_view_mode(0))

        loupe_ctrl.addWidget(self.prev_btn)
        loupe_ctrl.addStretch()
        loupe_ctrl.addWidget(self.play_video_btn)
        loupe_ctrl.addStretch()
        loupe_ctrl.addWidget(self.back_grid_btn)
        loupe_ctrl.addWidget(self.next_btn)
        loupe_lay.addLayout(loupe_ctrl)
        self.center_stack.addWidget(loupe_page)

        splitter.addWidget(self.center_stack)

        # Right Panel: Inspector (EXIF, Rating, Flag, Tags, Memo)
        right_panel = QWidget()
        right_panel.setMinimumWidth(260)
        right_panel.setMaximumWidth(340)
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(4, 0, 0, 0)
        right_lay.setSpacing(8)

        # EXIF Info Group
        info_group = QGroupBox("撮影情報 / メタデータ")
        info_form = QFormLayout(info_group)
        info_form.setSpacing(5)
        self.lbl_filename = QLabel("-")
        self.lbl_filename.setWordWrap(True)
        self.lbl_datetime = QLabel("-")
        self.lbl_camera = QLabel("-")
        self.lbl_lens = QLabel("-")
        self.lbl_lens.setWordWrap(True)
        self.lbl_exposure = QLabel("-")
        self.lbl_dim = QLabel("-")
        info_form.addRow("ファイル名:", self.lbl_filename)
        info_form.addRow("撮影日時:", self.lbl_datetime)
        info_form.addRow("カメラ:", self.lbl_camera)
        info_form.addRow("レンズ:", self.lbl_lens)
        info_form.addRow("露出設定:", self.lbl_exposure)
        info_form.addRow("解像度/長さ:", self.lbl_dim)

        self.open_folder_btn = QPushButton("保存先フォルダを開く")
        self.open_folder_btn.clicked.connect(self._open_selected_folder)
        info_form.addRow(self.open_folder_btn)
        right_lay.addWidget(info_group)

        # Rating & Flag Group
        eval_group = QGroupBox("レーティング & フラグ")
        eval_lay = QVBoxLayout(eval_group)

        star_row = QHBoxLayout()
        self.insp_star_btns: list[QPushButton] = []
        for s in range(1, 6):
            b = QPushButton("★")
            b.setFixedSize(30, 28)
            b.clicked.connect(lambda _c=False, val=s: self._set_selected_rating(val))
            self.insp_star_btns.append(b)
            star_row.addWidget(b)
        clear_star = QPushButton("0")
        clear_star.setFixedSize(28, 28)
        clear_star.setToolTip("レーティング解除 (0)")
        clear_star.clicked.connect(lambda: self._set_selected_rating(0))
        star_row.addWidget(clear_star)
        eval_lay.addLayout(star_row)

        flag_row = QHBoxLayout()
        self.btn_pick = QPushButton("採用 (P)")
        self.btn_pick.clicked.connect(lambda: self._set_selected_flag(1))
        self.btn_unflag = QPushButton("未設定 (U)")
        self.btn_unflag.clicked.connect(lambda: self._set_selected_flag(0))
        self.btn_reject = QPushButton("除外 (X)")
        self.btn_reject.clicked.connect(lambda: self._set_selected_flag(-1))
        flag_row.addWidget(self.btn_pick)
        flag_row.addWidget(self.btn_unflag)
        flag_row.addWidget(self.btn_reject)
        eval_lay.addLayout(flag_row)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("カラー:"))
        for cname, chex in COLOR_LABEL_MAP.items():
            cb = QPushButton("●")
            cb.setFixedSize(24, 24)
            cb.setStyleSheet(f"color: {chex}; font-size: 14px;")
            cb.clicked.connect(lambda _c=False, c=cname: self._set_selected_color(c))
            color_row.addWidget(cb)
        c_none = QPushButton("×")
        c_none.setFixedSize(24, 24)
        c_none.clicked.connect(lambda: self._set_selected_color(""))
        color_row.addWidget(c_none)
        eval_lay.addLayout(color_row)
        right_lay.addWidget(eval_group)

        # Tags & Memo Group
        tag_group = QGroupBox("タグ & メモ")
        tag_lay = QVBoxLayout(tag_group)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("例: ポートレート, 仙台, 夜景")
        tag_lay.addWidget(QLabel("タグ (カンマ区切り):"))
        tag_lay.addWidget(self.tags_edit)

        self.memo_edit = QTextEdit()
        self.memo_edit.setPlaceholderText("撮影メモ・現像メモ...")
        self.memo_edit.setMaximumHeight(90)
        tag_lay.addWidget(QLabel("メモ:"))
        tag_lay.addWidget(self.memo_edit)

        self.save_meta_btn = QPushButton("タグ・メモを保存")
        self.save_meta_btn.clicked.connect(self._save_tags_memo)
        tag_lay.addWidget(self.save_meta_btn)
        right_lay.addWidget(tag_group)

        right_lay.addStretch()

        # Delete buttons
        del_row = QHBoxLayout()
        self.del_catalog_btn = QPushButton("カタログから削除")
        self.del_catalog_btn.clicked.connect(lambda: self._delete_selected(False))
        self.del_disk_btn = QPushButton("ファイルも削除")
        self.del_disk_btn.setObjectName("DangerBtn")
        self.del_disk_btn.clicked.connect(lambda: self._delete_selected(True))
        del_row.addWidget(self.del_catalog_btn)
        del_row.addWidget(self.del_disk_btn)
        right_lay.addLayout(del_row)

        splitter.addWidget(right_panel)
        splitter.setSizes([240, 820, 290])
        root_layout.addWidget(splitter, 1)

    def _setup_shortcuts(self) -> None:
        for num in range(6):
            sc = QShortcut(QKeySequence(str(num)), self)
            sc.activated.connect(lambda n=num: self._set_selected_rating(n))
        QShortcut(QKeySequence("P"), self).activated.connect(lambda: self._set_selected_flag(1))
        QShortcut(QKeySequence("X"), self).activated.connect(lambda: self._set_selected_flag(-1))
        QShortcut(QKeySequence("U"), self).activated.connect(lambda: self._set_selected_flag(0))
        QShortcut(QKeySequence("G"), self).activated.connect(lambda: self._set_view_mode(0))
        QShortcut(QKeySequence("E"), self).activated.connect(lambda: self._set_view_mode(1))
        QShortcut(QKeySequence(Qt.Key.Key_Left), self).activated.connect(lambda: self._step_selection(-1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self).activated.connect(lambda: self._step_selection(1))

    def refresh_all(self) -> None:
        self._refresh_nav_tree()
        self._refresh_grid()

    def _refresh_nav_tree(self) -> None:
        self.nav_tree.clear()
        stats = self.db.get_stats()
        self.stats_label.setText(
            f"合計: {stats['total']} (写真 {stats['photos']} / 動画 {stats['videos']} / 採用 {stats['picks']})"
        )

        # Smart Collections
        all_item = QTreeWidgetItem([f"すべてのメディア ({stats['total']})"])
        all_item.setData(0, Qt.ItemDataRole.UserRole, ("all", None))
        self.nav_tree.addTopLevelItem(all_item)

        picks_item = QTreeWidgetItem([f"採用フラグ ({stats['picks']})"])
        picks_item.setData(0, Qt.ItemDataRole.UserRole, ("flag", 1))
        self.nav_tree.addTopLevelItem(picks_item)

        rated_item = QTreeWidgetItem([f"★3以上 ({stats['rated_3plus']})"])
        rated_item.setData(0, Qt.ItemDataRole.UserRole, ("rating", 3))
        self.nav_tree.addTopLevelItem(rated_item)

        # Shooting Date Hierarchy (Year -> Month -> Date)
        date_root = QTreeWidgetItem(["撮影日フォルダ"])
        date_root.setData(0, Qt.ItemDataRole.UserRole, ("all", None))
        self.nav_tree.addTopLevelItem(date_root)

        rows = self.db.get_date_tree()
        year_nodes: dict[str, QTreeWidgetItem] = {}
        month_nodes: dict[str, QTreeWidgetItem] = {}

        for r in rows:
            d = r["shoot_date"]  # YYYY-MM-DD
            y = d[:4]
            m = d[:7]
            cnt = r["total_count"]

            if y not in year_nodes:
                yn = QTreeWidgetItem([f"{y}年"])
                yn.setData(0, Qt.ItemDataRole.UserRole, ("date", y))
                date_root.addChild(yn)
                year_nodes[y] = yn

            if m not in month_nodes:
                mn = QTreeWidgetItem([f"{m}"])
                mn.setData(0, Qt.ItemDataRole.UserRole, ("date", m))
                year_nodes[y].addChild(mn)
                month_nodes[m] = mn

            dn = QTreeWidgetItem([f"{d} ({cnt})"])
            dn.setData(0, Qt.ItemDataRole.UserRole, ("date", d))
            month_nodes[m].addChild(dn)

        date_root.setExpanded(True)
        for yn in year_nodes.values():
            yn.setExpanded(True)

        # PC Folders currently indexed
        folder_root = QTreeWidgetItem(["PCフォルダ"])
        folder_root.setData(0, Qt.ItemDataRole.UserRole, ("all", None))
        self.nav_tree.addTopLevelItem(folder_root)
        for fr in self.db.get_folder_tree():
            fpath = fr["folder_path"]
            cnt = fr["total_count"]
            label = f"{Path(fpath).name or fpath} ({cnt})"
            fn = QTreeWidgetItem([label])
            fn.setToolTip(0, fpath)
            fn.setData(0, Qt.ItemDataRole.UserRole, ("folder", fpath))
            folder_root.addChild(fn)
        folder_root.setExpanded(True)

    def _on_nav_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, val = data
        self.filter_date_prefix = None
        self.filter_folder_prefix = None
        if kind == "all":
            self.flag_combo.setCurrentIndex(0)
            self.rating_combo.setCurrentIndex(0)
        elif kind == "flag":
            idx = self.flag_combo.findData(val)
            if idx >= 0:
                self.flag_combo.setCurrentIndex(idx)
        elif kind == "rating":
            idx = self.rating_combo.findData(val)
            if idx >= 0:
                self.rating_combo.setCurrentIndex(idx)
        elif kind == "date":
            self.filter_date_prefix = val
        elif kind == "folder":
            self.filter_folder_prefix = val
        self._refresh_grid()

    def _on_filter_changed(self) -> None:
        self.filter_media_type = self.type_combo.currentData()
        self.filter_min_rating = int(self.rating_combo.currentData() or 0)
        self.filter_flag = self.flag_combo.currentData()
        self.sort_by = self.sort_combo.currentData()
        self.filter_search = self.search_edit.text()
        self._refresh_grid()

    def _on_thumb_size_changed(self, value: int) -> None:
        self.thumb_size = value
        self._populate_grid_widgets()

    def _change_page(self, delta: int) -> None:
        total_pages = max(1, (len(self.current_items) + PAGE_SIZE - 1) // PAGE_SIZE)
        new_page = max(0, min(total_pages - 1, self.current_page + delta))
        if new_page != self.current_page:
            self.current_page = new_page
            self._populate_grid_widgets()
            self.scroll_area.verticalScrollBar().setValue(0)

    def _refresh_grid(self) -> None:
        self.current_items = self.db.query_media(
            date_prefix=self.filter_date_prefix,
            folder_prefix=self.filter_folder_prefix,
            media_type=self.filter_media_type,
            min_rating=self.filter_min_rating,
            flag_filter=self.filter_flag,
            search_text=self.filter_search,
            sort_by=self.sort_by,
        )
        total_pages = max(1, (len(self.current_items) + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.current_page >= total_pages:
            self.current_page = 0
        self._populate_grid_widgets()

    def _populate_grid_widgets(self) -> None:
        while self.grid_layout.count():
            child = self.grid_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self.cards.clear()

        if not self.current_items:
            empty_lbl = QLabel(
                "メディアがありません。\n右上の「＋ 取り込み」からSDカードやフォルダのα7V写真・動画を取り込んでください。"
            )
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setStyleSheet("color: #71717a; font-size: 14px; padding: 40px;")
            self.grid_layout.addWidget(empty_lbl, 0, 0)
            self._update_inspector(None)
            return

        total_items = len(self.current_items)
        total_pages = max(1, (total_items + PAGE_SIZE - 1) // PAGE_SIZE)
        self.current_page = max(0, min(total_pages - 1, self.current_page))
        start = self.current_page * PAGE_SIZE
        end = min(total_items, start + PAGE_SIZE)
        page_items = self.current_items[start:end]

        self.page_info_lbl.setText(f"{self.current_page + 1} / {total_pages} ページ (全 {total_items} 件)")
        self.prev_page_btn.setEnabled(self.current_page > 0)
        self.next_page_btn.setEnabled(self.current_page < total_pages - 1)

        avail_width = max(400, self.scroll_area.viewport().width() - 32)
        cols = max(1, avail_width // (self.thumb_size + 32))

        for idx, item in enumerate(page_items):
            card = MediaCard(item, thumb_size=self.thumb_size)
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            card.rating_changed.connect(self._on_card_rating_changed)
            if item["id"] == self.selected_id:
                card.set_selected(True)
            self.cards[int(item["id"])] = card
            self.grid_layout.addWidget(card, idx // cols, idx % cols)

        if self.selected_id not in self.cards and self.current_items:
            self._on_card_clicked(int(self.current_items[0]["id"]))
        elif self.selected_id in self.cards:
            self._update_inspector(self._get_item_by_id(self.selected_id))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.current_items and self.center_stack.currentIndex() == 0:
            self._populate_grid_widgets()

    def _get_item_by_id(self, item_id: Optional[int]) -> Optional[dict[str, Any]]:
        if item_id is None:
            return None
        for item in self.current_items:
            if int(item["id"]) == item_id:
                return item
        return None

    def _on_card_clicked(self, item_id: int) -> None:
        if self.selected_id in self.cards:
            self.cards[self.selected_id].set_selected(False)
        self.selected_id = item_id
        if item_id in self.cards:
            self.cards[item_id].set_selected(True)
        item = self._get_item_by_id(item_id)
        self._update_inspector(item)
        if self.center_stack.currentIndex() == 1:
            self._update_loupe_view(item)

    def _on_card_double_clicked(self, item_id: int) -> None:
        self._on_card_clicked(item_id)
        self._set_view_mode(1)

    def _on_card_rating_changed(self, item_id: int, new_rating: int) -> None:
        self.db.update_rating(item_id, new_rating)
        self._refresh_all_preserving_selection()

    def _set_view_mode(self, index: int) -> None:
        self.center_stack.setCurrentIndex(index)
        if index == 1:
            self._update_loupe_view(self._get_item_by_id(self.selected_id))

    def _update_loupe_view(self, item: Optional[dict[str, Any]]) -> None:
        if not item:
            self.loupe_image_label.setText("メディアがありません")
            self.play_video_btn.setVisible(False)
            return

        path = Path(item["file_path"])
        if item["media_type"] == "video":
            self.play_video_btn.setVisible(True)
            thumb = item.get("thumb_path", "")
            if thumb and Path(thumb).exists():
                pix = QPixmap(thumb)
                scaled = pix.scaled(
                    self.loupe_image_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.loupe_image_label.setPixmap(scaled)
            else:
                self.loupe_image_label.setText(f"動画ファイル: {item['file_name']}")
        else:
            self.play_video_btn.setVisible(False)
            pil_img = load_preview_image(path, max_dim=1800)
            if pil_img is not None:
                pix = _pil_to_qpixmap(pil_img)
                scaled = pix.scaled(
                    self.loupe_image_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.loupe_image_label.setPixmap(scaled)
            else:
                self.loupe_image_label.setText(f"プレビューを読み込めませんでした: {item['file_name']}")

    def _play_selected_video(self) -> None:
        item = self._get_item_by_id(self.selected_id)
        if item:
            QDesktopServices.openUrl(QUrl.fromLocalFile(item["file_path"]))

    def _step_selection(self, delta: int) -> None:
        if not self.current_items:
            return
        ids = [int(i["id"]) for i in self.current_items]
        if self.selected_id not in ids:
            self._on_card_clicked(ids[0])
            return
        idx = ids.index(self.selected_id)
        new_idx = max(0, min(len(ids) - 1, idx + delta))
        self._on_card_clicked(ids[new_idx])

    def _update_inspector(self, item: Optional[dict[str, Any]]) -> None:
        if not item:
            self.lbl_filename.setText("-")
            self.lbl_datetime.setText("-")
            self.lbl_camera.setText("-")
            self.lbl_lens.setText("-")
            self.lbl_exposure.setText("-")
            self.lbl_dim.setText("-")
            self.tags_edit.setText("")
            self.memo_edit.setPlainText("")
            return

        self.lbl_filename.setText(item["file_name"])
        self.lbl_filename.setToolTip(item["file_path"])
        self.lbl_datetime.setText(item["shoot_datetime"])
        self.lbl_camera.setText(item.get("camera_model") or "-")
        self.lbl_lens.setText(item.get("lens_model") or "-")

        exp_parts = [
            p for p in [item.get("focal_length"), item.get("aperture"), item.get("shutter_speed"), item.get("iso")] if p
        ]
        self.lbl_exposure.setText(" / ".join(exp_parts) if exp_parts else "-")

        dim_str = f"{item['width']} × {item['height']}" if item.get("width") else "-"
        if item["media_type"] == "video" and item.get("duration_sec"):
            dim_str += f" ({item['duration_sec']}秒)"
        self.lbl_dim.setText(dim_str)

        rating = int(item.get("rating", 0))
        for i, btn in enumerate(self.insp_star_btns, start=1):
            btn.setStyleSheet(f"color: {'#f59e0b' if i <= rating else '#52525b'}; font-size: 15px;")

        flag = int(item.get("flag", 0))
        self.btn_pick.setStyleSheet("background-color: #166534;" if flag == 1 else "")
        self.btn_reject.setStyleSheet("background-color: #7f1d1d;" if flag == -1 else "")
        self.btn_unflag.setStyleSheet("background-color: #3f3f46;" if flag == 0 else "")

        self.tags_edit.setText(item.get("tags", ""))
        self.memo_edit.setPlainText(item.get("memo", ""))

    def _set_selected_rating(self, rating: int) -> None:
        if self.selected_id is None:
            return
        self.db.update_rating(self.selected_id, rating)
        self._refresh_all_preserving_selection()

    def _set_selected_flag(self, flag: int) -> None:
        if self.selected_id is None:
            return
        self.db.update_flag(self.selected_id, flag)
        self._refresh_all_preserving_selection()

    def _set_selected_color(self, color: str) -> None:
        if self.selected_id is None:
            return
        self.db.update_color_label(self.selected_id, color)
        self._refresh_all_preserving_selection()

    def _save_tags_memo(self) -> None:
        if self.selected_id is None:
            return
        self.db.update_tags_memo(
            self.selected_id,
            self.tags_edit.text().strip(),
            self.memo_edit.toPlainText().strip(),
        )
        self._refresh_all_preserving_selection()

    def _open_selected_folder(self) -> None:
        item = self._get_item_by_id(self.selected_id)
        if item and Path(item["file_path"]).exists():
            _open_in_file_manager(Path(item["file_path"]))

    def _delete_selected(self, delete_disk: bool) -> None:
        item = self._get_item_by_id(self.selected_id)
        if not item:
            return
        if delete_disk:
            ans = QMessageBox.question(
                self,
                "確認",
                f"「{item['file_name']}」をPCのディスクからも完全に削除しますか？\n（この操作は元に戻せません）",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.db.delete_item(int(item["id"]), delete_file=delete_disk)
        self.selected_id = None
        self.refresh_all()

    def _refresh_all_preserving_selection(self) -> None:
        sel = self.selected_id
        self.refresh_all()
        if sel and sel in self.cards:
            self._on_card_clicked(sel)

    def _browse_and_show_folder(self) -> None:
        start_dir = self.filter_folder_prefix or ""
        folder = QFileDialog.getExistingDirectory(self, "表示するフォルダを選択", start_dir)
        if not folder:
            return
        folder_path = Path(folder)

        dlg = QProgressDialog("フォルダをスキャン中...", "キャンセル", 0, 0, self)
        dlg.setWindowTitle("フォルダ読み込み中")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()

        self._folder_worker = FolderLoadWorker(folder_path, self.db)

        def on_prog(cur: int, tot: int, msg: str) -> None:
            if tot > 0:
                dlg.setMaximum(tot)
                dlg.setValue(cur)
            dlg.setLabelText(msg)

        def on_done(added: int, relinked: int, total: int) -> None:
            dlg.close()
            self.filter_date_prefix = None
            self.filter_folder_prefix = str(folder_path)
            self.current_page = 0
            self.refresh_all()
            QMessageBox.information(
                self,
                "フォルダを表示",
                f"選択フォルダを読み込みました（検出 {total} 件）。\n\n・新規登録: {added} 件\n・移動後の再リンク: {relinked} 件\n（評価・フラグ・タグは引き継がれます）",
            )

        dlg.canceled.connect(self._folder_worker.cancel)
        self._folder_worker.progress.connect(on_prog)
        self._folder_worker.finished_load.connect(on_done)
        self._folder_worker.start()

    def _open_import_dialog(self) -> None:
        dlg = ImportDialog(self.db, parent=self)
        if dlg.exec():
            self.refresh_all()
