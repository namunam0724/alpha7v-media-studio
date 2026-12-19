"""Import dialog for scanning SD/CFexpress cards or folders and organizing by shooting date."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

SETTINGS_PATH = Path.home() / ".alpha7v_manager" / "settings.json"


def _load_import_settings() -> dict:
    try:
        if SETTINGS_PATH.exists():
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_import_settings(data: dict) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.database import CatalogDatabase
from core.importer import ImportResult, ScannedFile, import_files, scan_source_folder


class ScanWorker(QThread):
    progress = Signal(int, int, str)
    finished_scan = Signal(list)

    def __init__(self, source_dir: Path, db: CatalogDatabase) -> None:
        super().__init__()
        self.source_dir = source_dir
        self.db = db

    def run(self) -> None:
        files = scan_source_folder(
            self.source_dir,
            self.db,
            progress_cb=lambda i, t, name: self.progress.emit(i, t, name),
        )
        self.finished_scan.emit(files)


class ImportWorker(QThread):
    progress = Signal(int, int, str)
    finished_import = Signal(object)

    def __init__(
        self,
        scanned_files: list[ScannedFile],
        dest_root: Path,
        db: CatalogDatabase,
        folder_pattern: str,
        mode: str,
        skip_duplicates: bool,
    ) -> None:
        super().__init__()
        self.scanned_files = scanned_files
        self.dest_root = dest_root
        self.db = db
        self.folder_pattern = folder_pattern
        self.mode = mode
        self.skip_duplicates = skip_duplicates

    def run(self) -> None:
        res = import_files(
            scanned_files=self.scanned_files,
            dest_root=self.dest_root,
            db=self.db,
            folder_pattern=self.folder_pattern,
            mode=self.mode,
            skip_duplicates=self.skip_duplicates,
            progress_cb=lambda i, t, name: self.progress.emit(i, t, name),
        )
        self.finished_import.emit(res)


class ImportDialog(QDialog):
    """Dialog to import α7V photos/videos into shooting-date folders."""

    def __init__(self, db: CatalogDatabase, default_dest: Optional[Path] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.scanned_files: list[ScannedFile] = []
        self.imported_any = False

        self.setWindowTitle("メディアの取り込み (α7 V / SDカード対応)")
        self.resize(740, 560)
        self.setStyleSheet(
            """
            QDialog { background-color: #18181b; color: #f4f4f5; }
            QGroupBox {
                border: 1px solid #3f3f46; border-radius: 6px;
                margin-top: 10px; padding-top: 12px; font-weight: bold; color: #e4e4e7;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
            QLineEdit, QComboBox, QTreeWidget {
                background-color: #27272a; color: #f4f4f5;
                border: 1px solid #3f3f46; border-radius: 4px; padding: 5px;
            }
            QPushButton {
                background-color: #3f3f46; color: #f4f4f5;
                border-radius: 4px; padding: 6px 12px; font-weight: 600;
            }
            QPushButton:hover { background-color: #52525b; }
            QPushButton#PrimaryBtn { background-color: #2563eb; color: white; }
            QPushButton#PrimaryBtn:hover { background-color: #3b82f6; }
            QPushButton#PrimaryBtn:disabled { background-color: #1e3a8a; color: #9ca3af; }
            """
        )

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # 1. Source selection
        src_group = QGroupBox("1. 取り込み元 (SDカード / CFexpress / フォルダ)")
        src_lay = QHBoxLayout(src_group)
        self.src_edit = QLineEdit()
        self.src_edit.setPlaceholderText("例: D:\\ または /Volumes/Untitled (DCIM・M4ROOTを自動検出)")
        src_btn = QPushButton("参照...")
        src_btn.clicked.connect(self._browse_source)
        self.scan_btn = QPushButton("スキャン")
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self._start_scan)
        src_lay.addWidget(self.src_edit, 1)
        src_lay.addWidget(src_btn)
        src_lay.addWidget(self.scan_btn)
        layout.addWidget(src_group)

        # 2. Destination & Folder organization
        dst_group = QGroupBox("2. 保存先と撮影日フォルダ設定")
        dst_lay = QVBoxLayout(dst_group)

        row1 = QHBoxLayout()
        self.dst_edit = QLineEdit(str(default_dest or (Path.home() / "Pictures" / "Alpha7V")))
        dst_btn = QPushButton("保存先を選択...")
        dst_btn.clicked.connect(self._browse_dest)
        row1.addWidget(QLabel("保存先ルート:"))
        row1.addWidget(self.dst_edit, 1)
        row1.addWidget(dst_btn)
        dst_lay.addLayout(row1)

        row2 = QHBoxLayout()
        self.pattern_combo = QComboBox()
        self.pattern_combo.addItem("年 / 撮影日 (例: 2026/2026-12-14)", "YYYY/YYYY-MM-DD")
        self.pattern_combo.addItem("年 / 年月 / 撮影日 (例: 2026/2026-12/2026-12-14)", "YYYY/YYYY-MM/YYYY-MM-DD")
        self.pattern_combo.addItem("撮影日のみ (例: 2026-12-14)", "YYYY-MM-DD")

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("コピーして整理 (推奨・元データ保持)", "copy")
        self.mode_combo.addItem("移動して整理 (元フォルダから移動)", "move")
        self.mode_combo.addItem("現在の場所のままカタログ登録", "register_in_place")

        row2.addWidget(QLabel("フォルダ構造:"))
        row2.addWidget(self.pattern_combo, 1)
        row2.addWidget(QLabel("取り込み方法:"))
        row2.addWidget(self.mode_combo, 1)
        dst_lay.addLayout(row2)

        self.skip_dup_chk = QCheckBox("すでにカタログに登録済みの重複ファイルをスキップする")
        self.skip_dup_chk.setChecked(True)
        dst_lay.addWidget(self.skip_dup_chk)
        layout.addWidget(dst_group)

        # 3. Preview tree
        prev_group = QGroupBox("3. 検出されたファイル (撮影日別プレビュー)")
        prev_lay = QVBoxLayout(prev_group)
        self.summary_label = QLabel("「スキャン」を押してメディアを検出してください。")
        self.summary_label.setStyleSheet("color: #a1a1aa;")
        prev_lay.addWidget(self.summary_label)

        self.preview_tree = QTreeWidget()
        self.preview_tree.setHeaderLabels(["撮影日 / ファイル名", "種類", "カメラ / レンズ", "状態"])
        self.preview_tree.setColumnWidth(0, 260)
        self.preview_tree.setColumnWidth(1, 80)
        self.preview_tree.setColumnWidth(2, 220)
        prev_lay.addWidget(self.preview_tree)
        layout.addWidget(prev_group, 1)

        # 4. Progress & Action buttons
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("閉じる")
        self.cancel_btn.clicked.connect(self.reject)
        self.import_btn = QPushButton("取り込み開始")
        self.import_btn.setObjectName("PrimaryBtn")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._start_import)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.import_btn)
        layout.addLayout(btn_row)

        self._load_settings(default_dest)
        self.src_edit.editingFinished.connect(self._save_settings)
        self.dst_edit.editingFinished.connect(self._save_settings)
        self.pattern_combo.currentIndexChanged.connect(self._save_settings)
        self.mode_combo.currentIndexChanged.connect(self._save_settings)
        self.skip_dup_chk.stateChanged.connect(self._save_settings)

    def _load_settings(self, default_dest: Optional[Path]) -> None:
        cfg = _load_import_settings()
        if cfg.get("source_dir"):
            self.src_edit.setText(str(cfg["source_dir"]))
        if cfg.get("dest_dir"):
            self.dst_edit.setText(str(cfg["dest_dir"]))
        elif default_dest:
            self.dst_edit.setText(str(default_dest))
        if cfg.get("folder_pattern"):
            idx = self.pattern_combo.findData(cfg["folder_pattern"])
            if idx >= 0:
                self.pattern_combo.setCurrentIndex(idx)
        if cfg.get("mode"):
            idx = self.mode_combo.findData(cfg["mode"])
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
        if "skip_duplicates" in cfg:
            self.skip_dup_chk.setChecked(bool(cfg["skip_duplicates"]))

    def _save_settings(self) -> None:
        _save_import_settings(
            {
                "source_dir": self.src_edit.text().strip(),
                "dest_dir": self.dst_edit.text().strip(),
                "folder_pattern": self.pattern_combo.currentData(),
                "mode": self.mode_combo.currentData(),
                "skip_duplicates": self.skip_dup_chk.isChecked(),
            }
        )

    def _browse_source(self) -> None:
        start_dir = self.src_edit.text().strip()
        folder = QFileDialog.getExistingDirectory(self, "取り込み元フォルダ / SDカードを選択", start_dir)
        if folder:
            self.src_edit.setText(folder)
            self._save_settings()

    def _browse_dest(self) -> None:
        start_dir = self.dst_edit.text().strip()
        folder = QFileDialog.getExistingDirectory(self, "保存先ルートフォルダを選択", start_dir)
        if folder:
            self.dst_edit.setText(folder)
            self._save_settings()

    def _start_scan(self) -> None:
        self._save_settings()
        src = Path(self.src_edit.text().strip())
        if not src.exists() or not src.is_dir():
            QMessageBox.warning(self, "エラー", "有効な取り込み元フォルダを選択してください。")
            return

        self.scan_btn.setEnabled(False)
        self.import_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.summary_label.setText("スキャン中...")

        self._scan_worker = ScanWorker(src, self.db)
        self._scan_worker.progress.connect(self._on_progress)
        self._scan_worker.finished_scan.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _on_progress(self, current: int, total: int, name: str) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)
            self.summary_label.setText(f"処理中 ({current}/{total}): {name}")

    def _on_scan_finished(self, files: list[ScannedFile]) -> None:
        self.scanned_files = files
        self.scan_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.preview_tree.clear()

        if not files:
            self.summary_label.setText("対応する画像・動画ファイルが見つかりませんでした。")
            self.import_btn.setEnabled(False)
            return

        date_groups: dict[str, list[ScannedFile]] = {}
        dup_count = 0
        photo_count = 0
        video_count = 0
        for sf in files:
            d = sf.meta["shoot_date"]
            date_groups.setdefault(d, []).append(sf)
            if sf.is_duplicate:
                dup_count += 1
            if sf.meta["media_type"] == "photo":
                photo_count += 1
            else:
                video_count += 1

        for d in sorted(date_groups.keys(), reverse=True):
            group_items = date_groups[d]
            parent_item = QTreeWidgetItem([f"{d} ({len(group_items)}件)", "", "", ""])
            for sf in group_items:
                cam = sf.meta.get("camera_model", "")
                lens = sf.meta.get("lens_model", "")
                cam_str = f"{cam} / {lens}".strip(" /")
                kind = "動画" if sf.meta["media_type"] == "video" else sf.meta["file_ext"].upper().lstrip(".")
                status = "重複 (スキップ対象)" if sf.is_duplicate else "新規"
                child = QTreeWidgetItem([sf.source_path.name, kind, cam_str, status])
                if sf.is_duplicate:
                    child.setForeground(3, Qt.GlobalColor.yellow)
                else:
                    child.setForeground(3, Qt.GlobalColor.green)
                parent_item.addChild(child)
            self.preview_tree.addTopLevelItem(parent_item)
            parent_item.setExpanded(len(date_groups) <= 5)

        self.summary_label.setText(
            f"検出: 計 {len(files)} 件（写真 {photo_count} / 動画 {video_count} / 重複 {dup_count}）"
        )
        self.import_btn.setEnabled(True)

    def _start_import(self) -> None:
        self._save_settings()
        dest = Path(self.dst_edit.text().strip())
        mode = self.mode_combo.currentData()
        if mode != "register_in_place":
            try:
                dest.mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                QMessageBox.critical(self, "エラー", f"保存先フォルダを作成できません:\n{exc}")
                return

        self.import_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(self.scanned_files))

        self._import_worker = ImportWorker(
            scanned_files=self.scanned_files,
            dest_root=dest,
            db=self.db,
            folder_pattern=self.pattern_combo.currentData(),
            mode=mode,
            skip_duplicates=self.skip_dup_chk.isChecked(),
        )
        self._import_worker.progress.connect(self._on_progress)
        self._import_worker.finished_import.connect(self._on_import_finished)
        self._import_worker.start()

    def _on_import_finished(self, res: ImportResult) -> None:
        self.progress_bar.setVisible(False)
        self.scan_btn.setEnabled(True)
        self.imported_any = res.imported_count > 0

        msg = (
            f"取り込みが完了しました。\n\n"
            f"・取り込み成功: {res.imported_count} 件\n"
            f"・重複スキップ: {res.skipped_duplicates} 件\n"
            f"・エラー: {res.error_count} 件"
        )
        if res.errors:
            msg += "\n\nエラー詳細:\n" + "\n".join(res.errors[:5])
        QMessageBox.information(self, "取り込み完了", msg)
        if res.imported_count > 0:
            self.accept()
