"""e-Okul Fotoğraf Küçültme ve Hazırlama Masaüstü Form Uygulaması (PyQt5)."""

from __future__ import annotations

import io
import os
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont, QIcon, QImage, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QDialog,
)

from eokul_core import (
    CROP_AUTO_FACE,
    CROP_CENTER,
    CROP_PAD_WHITE,
    CROP_STRETCH,
    CROP_TOP_CENTER,
    DEFAULT_DPI,
    DEFAULT_HEIGHT,
    DEFAULT_MAX_KB,
    DEFAULT_MIN_KB,
    DEFAULT_WIDTH,
    NAME_KEEP,
    NAME_SCHOOL_NO,
    ConvertSettings,
    collect_image_files,
    compute_target_filename,
    convert_single_image,
    detect_largest_face,
    detect_magic_format,
    is_blank_image,
    open_normalized_rgb,
    resource_path,
    write_blank_report,
)


@dataclass
class QueueItem:
    source_path: str
    rel_folder: str
    filename: str
    file_size_bytes: int
    real_format: str
    is_fake_jpg: bool
    width: int
    height: int
    dpi: Tuple[int, int]
    is_blank: bool
    error: Optional[str] = None
    converted_size: Optional[int] = None
    converted_path: Optional[str] = None
    status_text: str = "Bekliyor"
    status_kind: str = "pending"  # pending | warn | ok | skipped | error


def pil_to_qpixmap(pil_img: Image.Image) -> QPixmap:
    """Convert a PIL RGB Image to QPixmap cleanly."""
    rgb = pil_img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def bytes_to_kb_str(num_bytes: int) -> str:
    return f"{num_bytes / 1024.0:.1f} KB"


class ScanWorker(QThread):
    """Background worker that scans files quickly without blocking the GUI."""

    progress = pyqtSignal(int, int)
    finished_scan = pyqtSignal(list)

    def __init__(self, paths: List[str], include_subfolders: bool, existing_paths: set):
        super().__init__()
        self.paths = paths
        self.include_subfolders = include_subfolders
        self.existing_paths = existing_paths
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        raw_files = collect_image_files(self.paths, self.include_subfolders)
        raw_files = [
            (fp, rel) for fp, rel in raw_files if fp not in self.existing_paths
        ]
        total = len(raw_files)
        results: List[QueueItem] = []

        for idx, (fp, rel) in enumerate(raw_files, 1):
            if self._cancelled:
                break
            fn = os.path.basename(fp)
            ext = os.path.splitext(fn)[1].lower()
            real_fmt = detect_magic_format(fp)
            is_fake = ext in (".jpg", ".jpeg") and real_fmt != "JPEG"

            try:
                fsize = os.path.getsize(fp)
                rgb, dpi, _ = open_normalized_rgb(fp)
                blank = is_blank_image(rgb)
                if blank:
                    status_text = "Boş (Beyaz)"
                    status_kind = "warn"
                elif is_fake:
                    status_text = f"Sahte JPG ({real_fmt})"
                    status_kind = "warn"
                else:
                    status_text = "Bekliyor"
                    status_kind = "pending"

                results.append(
                    QueueItem(
                        source_path=fp,
                        rel_folder=rel,
                        filename=fn,
                        file_size_bytes=fsize,
                        real_format=real_fmt,
                        is_fake_jpg=is_fake,
                        width=rgb.width,
                        height=rgb.height,
                        dpi=dpi,
                        is_blank=blank,
                        status_text=status_text,
                        status_kind=status_kind,
                    )
                )
            except Exception as exc:
                results.append(
                    QueueItem(
                        source_path=fp,
                        rel_folder=rel,
                        filename=fn,
                        file_size_bytes=os.path.getsize(fp) if os.path.exists(fp) else 0,
                        real_format=real_fmt,
                        is_fake_jpg=is_fake,
                        width=0,
                        height=0,
                        dpi=(0, 0),
                        is_blank=False,
                        error=str(exc),
                        status_text="Okuma Hatası",
                        status_kind="error",
                    )
                )

            if idx % 10 == 0 or idx == total:
                self.progress.emit(idx, total)

        self.finished_scan.emit(results)


class ConvertWorker(QThread):
    """Background worker that converts all queued photos to e-Okul JPEG format."""

    row_updated = pyqtSignal(int, object)
    progress = pyqtSignal(int, int, str)
    finished_convert = pyqtSignal(dict)

    def __init__(
        self,
        items: List[QueueItem],
        settings: ConvertSettings,
        output_dir: str,
    ):
        super().__init__()
        self.items = items
        self.settings = settings
        self.output_dir = output_dir
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        total = len(self.items)
        ok_count = 0
        skipped_count = 0
        error_count = 0
        blanks: List[Tuple[str, str]] = []
        errors: List[Tuple[str, str, str]] = []

        os.makedirs(self.output_dir, exist_ok=True)

        for idx, item in enumerate(self.items):
            if self._cancelled:
                break

            res = convert_single_image(
                source_path=item.source_path,
                settings=self.settings,
                output_dir=self.output_dir,
                rel_folder=item.rel_folder,
                write_disk=True,
            )

            if res.is_blank:
                blanks.append((item.rel_folder, item.filename))

            if res.error:
                error_count += 1
                errors.append((item.rel_folder, item.filename, res.error))
            elif res.skipped:
                skipped_count += 1
            else:
                ok_count += 1

            self.row_updated.emit(idx, res)
            self.progress.emit(idx + 1, total, item.filename)

        report_path = None
        if self.settings.save_report and not self._cancelled:
            report_path = write_blank_report(
                output_dir=self.output_dir,
                total=ok_count + skipped_count + error_count,
                blanks=blanks,
                errors=errors,
                skipped_blanks=self.settings.skip_blank_images,
            )

        self.finished_convert.emit(
            {
                "cancelled": self._cancelled,
                "total": total,
                "ok": ok_count,
                "skipped": skipped_count,
                "errors": error_count,
                "blanks": blanks,
                "error_list": errors,
                "report_path": report_path,
                "output_dir": self.output_dir,
            }
        )


class ReportDialog(QDialog):
    """Simple readable dialog displaying blank/error photos report."""

    def __init__(self, title: str, text: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(620, 440)
        layout = QVBoxLayout(self)
        editor = QTextEdit()
        editor.setReadOnly(True)
        editor.setFont(QFont("Consolas", 10))
        editor.setPlainText(text)
        layout.addWidget(editor)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_close = QPushButton("Kapat")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)


STYLESHEET = """
QMainWindow {
    background-color: #F1F5F9;
}
QWidget {
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 9.5pt;
    color: #1E293B;
}
QFrame#HeaderBar {
    background-color: #1E3A5F;
    border: none;
}
QLabel#AppTitle {
    color: #FFFFFF;
    font-size: 14pt;
    font-weight: 700;
}
QLabel#AppSubtitle {
    color: #CBD5E1;
    font-size: 9pt;
}
QLabel#StdBadge {
    background-color: #C8102E;
    color: #FFFFFF;
    font-size: 8.5pt;
    font-weight: 600;
    padding: 5px 12px;
    border-radius: 12px;
}
QFrame#Card, QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
}
QGroupBox {
    font-weight: 700;
    color: #1E3A5F;
    margin-top: 10px;
    padding-top: 12px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    background-color: #FFFFFF;
}
QFrame#DropBanner {
    background-color: #EFF6FF;
    border: 1.5px dashed #3B82F6;
    border-radius: 8px;
}
QLabel#DropLabel {
    color: #1D4ED8;
    font-weight: 600;
}
QLabel#PreviewFrame {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
}
QLabel#MetaBox {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 8.5pt;
    color: #334155;
}
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
    color: #1E293B;
}
QPushButton:hover {
    background-color: #F8FAFC;
    border-color: #94A3B8;
}
QPushButton:disabled {
    background-color: #E2E8F0;
    color: #94A3B8;
    border-color: #CBD5E1;
}
QPushButton#HeaderBtn {
    background-color: #2B4F7E;
    color: #FFFFFF;
    border: 1px solid #4A72A8;
    padding: 7px 14px;
}
QPushButton#HeaderBtn:hover {
    background-color: #356099;
}
QPushButton#PrimaryBtn {
    background-color: #0F766E;
    color: #FFFFFF;
    border: none;
    padding: 9px 20px;
    font-size: 10pt;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0D645D;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #94A3B8;
}
QPushButton#DangerBtn {
    background-color: #DC2626;
    color: #FFFFFF;
    border: none;
    padding: 9px 16px;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 5px;
    padding: 5px 8px;
    min-height: 22px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #2563EB;
}
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    gridline-color: #E2E8F0;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
}
QHeaderView::section {
    background-color: #F1F5F9;
    color: #334155;
    font-weight: 700;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
}
QProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 6px;
    height: 18px;
    text-align: center;
    font-weight: 600;
    color: #0F172A;
}
QProgressBar::chunk {
    background-color: #0F766E;
    border-radius: 6px;
}
QFrame#BrandBar {
    background-color: #E2E8F0;
    border-top: 1px solid #CBD5E1;
}
QLabel#BrandSchool {
    color: #1E3A5F;
    font-weight: 700;
    font-size: 8.8pt;
}
QLabel#BrandCredit {
    background-color: #1E3A5F;
    color: #FFFFFF;
    font-weight: 700;
    font-size: 8.5pt;
    padding: 3px 10px;
    border-radius: 10px;
}
"""


def load_brand_logo_pixmap(size_px: int) -> Optional[QPixmap]:
    """Load transparent circular Gazi MTAL logo (falls back to images.jpeg dynamically)."""
    candidates = [
        resource_path(os.path.join("assets", "gazimtal_logo.png")),
        resource_path(os.path.join("assets", "images.jpeg")),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "images.jpeg"),
        resource_path(os.path.join("assets", "app_icon.png")),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            if path.lower().endswith(".png"):
                pm = QPixmap(path)
                if not pm.isNull():
                    return pm.scaled(size_px, size_px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            else:
                try:
                    with Image.open(path) as raw:
                        rgb = raw.convert("RGB")
                        side = min(rgb.width, rgb.height)
                        left = (rgb.width - side) // 2
                        top = (rgb.height - side) // 2
                        sq = rgb.crop((left, top, left + side, top + side)).resize(
                            (256, 256), Image.Resampling.LANCZOS
                        ).convert("RGBA")
                        mask = Image.new("L", (256, 256), 0)
                        ImageDraw.Draw(mask).ellipse((2, 2, 253, 253), fill=255)
                        circ = Image.composite(sq, Image.new("RGBA", (256, 256), (0, 0, 0, 0)), mask)
                        data = circ.tobytes("raw", "RGBA")
                        qimg = QImage(data, 256, 256, 256 * 4, QImage.Format_RGBA8888)
                        return QPixmap.fromImage(qimg.copy()).scaled(
                            size_px, size_px, Qt.KeepAspectRatio, Qt.SmoothTransformation
                        )
                except Exception:
                    pass
    return None


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Gazi MTAL — e-Okul Fotoğraf Küçültme Programı (MKAVAKLI-2026)")
        self.resize(1240, 825)
        self.setMinimumSize(1040, 700)
        self.setAcceptDrops(True)

        logo_pm = load_brand_logo_pixmap(128)
        icon_ico = resource_path(os.path.join("assets", "app_icon.ico"))
        if logo_pm is not None:
            self.setWindowIcon(QIcon(logo_pm))
        elif os.path.exists(icon_ico):
            self.setWindowIcon(QIcon(icon_ico))

        self.items: List[QueueItem] = []
        self.visible_indices: List[int] = []
        self.scan_worker: Optional[ScanWorker] = None
        self.convert_worker: Optional[ConvertWorker] = None
        self.last_report_path: Optional[str] = None
        self.last_output_dir: Optional[str] = None
        self._preview_cache_path: Optional[str] = None
        self._preview_cache_rgb: Optional[Image.Image] = None
        self._preview_cache_face: Optional[Tuple[int, int, int, int]] = None
        self._preview_cache_blank: bool = False

        self._build_ui()
        self.setStyleSheet(STYLESHEET)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---- TOP HEADER BAR ----
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(78)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 8, 18, 8)
        h_layout.setSpacing(12)

        # Elazığ Gazi MTAL Circular Logo
        self.lbl_header_logo = QLabel()
        self.lbl_header_logo.setFixedSize(58, 58)
        self.lbl_header_logo.setAlignment(Qt.AlignCenter)
        hdr_logo_pm = load_brand_logo_pixmap(56)
        if hdr_logo_pm is not None:
            self.lbl_header_logo.setPixmap(hdr_logo_pm)
        h_layout.addWidget(self.lbl_header_logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_title = QLabel("Gazi MTAL — e-Okul Fotoğraf Küçültme Aracı")
        lbl_title.setObjectName("AppTitle")
        lbl_sub = QLabel(
            "Elazığ Gazi MTAL  •  Yüz algılama ve gerçek JPEG ile e-Okul hazırlama"
        )
        lbl_sub.setObjectName("AppSubtitle")
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)
        h_layout.addLayout(title_col, 1)

        badge = QLabel("MEB: 133×171 px  •  300 DPI  •  20–150 KB  •  Gerçek JPEG")
        badge.setObjectName("StdBadge")
        h_layout.addWidget(badge)

        self.btn_add_folder = QPushButton("Klasör Seç")
        self.btn_add_folder.setObjectName("HeaderBtn")
        self.btn_add_folder.clicked.connect(self.on_add_folder)

        self.btn_add_files = QPushButton("Fotoğraf Seç")
        self.btn_add_files.setObjectName("HeaderBtn")
        self.btn_add_files.clicked.connect(self.on_add_files)

        self.btn_clear = QPushButton("Temizle")
        self.btn_clear.setObjectName("HeaderBtn")
        self.btn_clear.clicked.connect(self.on_clear_list)

        h_layout.addWidget(self.btn_add_folder)
        h_layout.addWidget(self.btn_add_files)
        h_layout.addWidget(self.btn_clear)
        root_layout.addWidget(header)

        # ---- BODY CONTENT ----
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(14, 12, 14, 12)
        body_layout.setSpacing(10)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(8)

        # ==== LEFT PANEL: DROP + OUTPUT + TABLE ====
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        # Drag & Drop banner
        drop_banner = QFrame()
        drop_banner.setObjectName("DropBanner")
        drop_banner.setFixedHeight(44)
        db_layout = QHBoxLayout(drop_banner)
        db_layout.setContentsMargins(14, 4, 14, 4)
        lbl_drop = QLabel(
            "Fotoğrafları veya sınıf klasörlerini doğrudan bu pencereye sürükleyip bırakabilirsiniz (JPG, PNG, BMP, WEBP)"
        )
        lbl_drop.setObjectName("DropLabel")
        db_layout.addWidget(lbl_drop)
        left_layout.addWidget(drop_banner)

        # Output folder card
        out_card = QFrame()
        out_card.setObjectName("Card")
        out_layout = QGridLayout(out_card)
        out_layout.setContentsMargins(12, 10, 12, 10)
        out_layout.setHorizontalSpacing(8)
        out_layout.setVerticalSpacing(6)

        lbl_out = QLabel("Çıktı Klasörü:")
        lbl_out.setStyleSheet("font-weight: 700; color: #1E3A5F;")
        self.edit_output = QLineEdit()
        self.edit_output.setPlaceholderText(
            "Kaydedilecek klasörü seçin (klasör eklendiğinde otomatik 'eOkul_Hazir' önerilir)"
        )
        self.btn_browse_out = QPushButton("Gözat...")
        self.btn_browse_out.clicked.connect(self.on_browse_output)

        self.chk_subfolders = QCheckBox(
            "Alt klasörleri dahil et ve çıktı klasöründe sınıf klasör yapısını koru"
        )
        self.chk_subfolders.setChecked(True)

        out_layout.addWidget(lbl_out, 0, 0)
        out_layout.addWidget(self.edit_output, 0, 1)
        out_layout.addWidget(self.btn_browse_out, 0, 2)
        out_layout.addWidget(self.chk_subfolders, 1, 0, 1, 3)
        left_layout.addWidget(out_card)

        # Stats + filter bar
        stats_row = QHBoxLayout()
        self.lbl_stats = QLabel("Liste boş — klasör veya fotoğraf ekleyin.")
        self.lbl_stats.setStyleSheet("font-weight: 600; color: #334155;")
        stats_row.addWidget(self.lbl_stats, 1)

        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(
            ["Tümü", "Sadece Boş (Beyaz)", "Sadece Sahte JPG / Uyarılı", "Sadece Hatalı"]
        )
        self.cmb_filter.setFixedWidth(190)
        self.cmb_filter.currentIndexChanged.connect(self.refresh_table)
        stats_row.addWidget(QLabel("Filtre:"))
        stats_row.addWidget(self.cmb_filter)
        left_layout.addLayout(stats_row)

        # File Queue Table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["#", "Klasör / Sınıf", "Dosya Adı", "Orijinal Bilgi", "Hedef Dosya Adı", "Durum"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(0, 42)
        self.table.setColumnWidth(1, 95)

        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        left_layout.addWidget(self.table, 1)

        splitter.addWidget(left_widget)

        # ==== RIGHT PANEL: LIVE PREVIEW + SETTINGS ====
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        # Live Before / After Preview Card
        preview_group = QGroupBox("Canlı Önizleme (Önce / Sonra — Gerçek 133×171 Boyut)")
        pv_layout = QVBoxLayout(preview_group)
        pv_layout.setContentsMargins(12, 12, 12, 10)
        pv_layout.setSpacing(6)

        img_row = QHBoxLayout()
        img_row.setSpacing(12)

        # Before side
        before_col = QVBoxLayout()
        before_col.setSpacing(5)
        lbl_b_hdr = QLabel("ÖNCE (Orijinal)")
        lbl_b_hdr.setAlignment(Qt.AlignCenter)
        lbl_b_hdr.setStyleSheet("font-weight: 700; color: #475569; font-size: 8.5pt;")
        self.lbl_before_img = QLabel("Fotoğraf seçin")
        self.lbl_before_img.setObjectName("PreviewFrame")
        self.lbl_before_img.setFixedSize(135, 173)
        self.lbl_before_img.setAlignment(Qt.AlignCenter)
        self.lbl_before_meta = QLabel("—")
        self.lbl_before_meta.setObjectName("MetaBox")
        self.lbl_before_meta.setWordWrap(True)
        self.lbl_before_meta.setMinimumHeight(56)
        before_col.addWidget(lbl_b_hdr)
        before_col.addWidget(self.lbl_before_img, 0, Qt.AlignHCenter)
        before_col.addWidget(self.lbl_before_meta)

        # After side
        after_col = QVBoxLayout()
        after_col.setSpacing(5)
        lbl_a_hdr = QLabel("SONRA (e-Okul 133×171)")
        lbl_a_hdr.setAlignment(Qt.AlignCenter)
        lbl_a_hdr.setStyleSheet("font-weight: 700; color: #0F766E; font-size: 8.5pt;")
        self.lbl_after_img = QLabel("Önizleme")
        self.lbl_after_img.setObjectName("PreviewFrame")
        self.lbl_after_img.setFixedSize(135, 173)
        self.lbl_after_img.setAlignment(Qt.AlignCenter)
        self.lbl_after_meta = QLabel("—")
        self.lbl_after_meta.setObjectName("MetaBox")
        self.lbl_after_meta.setWordWrap(True)
        self.lbl_after_meta.setMinimumHeight(56)
        after_col.addWidget(lbl_a_hdr)
        after_col.addWidget(self.lbl_after_img, 0, Qt.AlignHCenter)
        after_col.addWidget(self.lbl_after_meta)

        img_row.addLayout(before_col)
        img_row.addLayout(after_col)
        pv_layout.addLayout(img_row)

        self.chk_show_face_box = QCheckBox(
            "Orijinal önizlemede algılanan yüz çerçevesini göster"
        )
        self.chk_show_face_box.setChecked(True)
        self.chk_show_face_box.stateChanged.connect(self.update_live_preview)
        pv_layout.addWidget(self.chk_show_face_box)

        right_layout.addWidget(preview_group)

        # Conversion Settings Card
        settings_group = QGroupBox("Dönüştürme ve Kadraj Ayarları")
        st_layout = QGridLayout(settings_group)
        st_layout.setContentsMargins(12, 12, 12, 10)
        st_layout.setHorizontalSpacing(8)
        st_layout.setVerticalSpacing(6)

        # Crop mode
        st_layout.addWidget(QLabel("Kadraj / Kırpma:"), 0, 0)
        self.cmb_crop = QComboBox()
        self.cmb_crop.addItem("Yüz Odaklı Akıllı Vesikalık (OpenCV - Önerilen)", CROP_AUTO_FACE)
        self.cmb_crop.addItem("Üstten Odaklı Vesikalık Kırp", CROP_TOP_CENTER)
        self.cmb_crop.addItem("Ortadan Kırp", CROP_CENTER)
        self.cmb_crop.addItem("Orantılı Sığdır (Beyaz Dolgulu)", CROP_PAD_WHITE)
        self.cmb_crop.addItem("Tam Esnet (133×171)", CROP_STRETCH)
        self.cmb_crop.currentIndexChanged.connect(self.update_live_preview)
        st_layout.addWidget(self.cmb_crop, 0, 1, 1, 3)

        # Naming mode
        st_layout.addWidget(QLabel("Dosya Adı:"), 1, 0)
        self.cmb_naming = QComboBox()
        self.cmb_naming.addItem("Orijinal adı koru (Örn: 1203 AD SOYAD.jpg)", NAME_KEEP)
        self.cmb_naming.addItem("Sadece okul numarası (Örn: 1203.jpg)", NAME_SCHOOL_NO)
        self.cmb_naming.currentIndexChanged.connect(self.on_naming_changed)
        st_layout.addWidget(self.cmb_naming, 1, 1, 1, 3)

        # Technical dimensions row
        st_layout.addWidget(QLabel("Genişlik × Yükseklik:"), 2, 0)
        dim_box = QHBoxLayout()
        dim_box.setSpacing(6)
        self.spin_w = QSpinBox()
        self.spin_w.setRange(50, 2000)
        self.spin_w.setValue(DEFAULT_WIDTH)
        self.spin_w.setSuffix(" px")
        self.spin_w.valueChanged.connect(self.update_live_preview)
        self.spin_h = QSpinBox()
        self.spin_h.setRange(50, 2000)
        self.spin_h.setValue(DEFAULT_HEIGHT)
        self.spin_h.setSuffix(" px")
        self.spin_h.valueChanged.connect(self.update_live_preview)
        dim_box.addWidget(self.spin_w)
        dim_box.addWidget(QLabel("×"))
        dim_box.addWidget(self.spin_h)
        st_layout.addLayout(dim_box, 2, 1, 1, 3)

        # KB & DPI row
        st_layout.addWidget(QLabel("Boyut (KB) / DPI:"), 3, 0)
        kb_box = QHBoxLayout()
        kb_box.setSpacing(6)
        self.spin_min_kb = QSpinBox()
        self.spin_min_kb.setRange(1, 500)
        self.spin_min_kb.setValue(DEFAULT_MIN_KB)
        self.spin_min_kb.setSuffix(" KB")
        self.spin_min_kb.valueChanged.connect(self.update_live_preview)

        self.spin_max_kb = QSpinBox()
        self.spin_max_kb.setRange(10, 5000)
        self.spin_max_kb.setValue(DEFAULT_MAX_KB)
        self.spin_max_kb.setSuffix(" KB")
        self.spin_max_kb.valueChanged.connect(self.update_live_preview)

        self.spin_dpi = QSpinBox()
        self.spin_dpi.setRange(72, 600)
        self.spin_dpi.setValue(DEFAULT_DPI)
        self.spin_dpi.setSuffix(" DPI")
        self.spin_dpi.valueChanged.connect(self.update_live_preview)

        kb_box.addWidget(self.spin_min_kb)
        kb_box.addWidget(QLabel("–"))
        kb_box.addWidget(self.spin_max_kb)
        kb_box.addWidget(self.spin_dpi)
        st_layout.addLayout(kb_box, 3, 1, 1, 3)

        # Checkboxes
        self.chk_skip_blank = QCheckBox(
            "Tamamen boş (bembeyaz) fotoğrafları çıktıda hariç tut"
        )
        self.chk_skip_blank.setChecked(False)
        st_layout.addWidget(self.chk_skip_blank, 4, 0, 1, 4)

        self.chk_save_report = QCheckBox(
            "Dönüştürme sonunda boş/hatalı fotoğraf raporunu (.txt) kaydet"
        )
        self.chk_save_report.setChecked(True)
        st_layout.addWidget(self.chk_save_report, 5, 0, 1, 4)

        # Reset defaults button
        btn_reset = QPushButton("MEB Varsayılanına Dön (133×171, 20–150 KB, 300 DPI)")
        btn_reset.clicked.connect(self.on_reset_defaults)
        st_layout.addWidget(btn_reset, 6, 0, 1, 4)

        right_layout.addWidget(settings_group)
        right_layout.addStretch()

        splitter.addWidget(right_widget)
        splitter.setSizes([740, 470])
        body_layout.addWidget(splitter, 1)

        # ---- BOTTOM ACTION & PROGRESS BAR ----
        footer = QFrame()
        footer.setObjectName("Card")
        f_layout = QVBoxLayout(footer)
        f_layout.setContentsMargins(12, 10, 12, 10)
        f_layout.setSpacing(8)

        prog_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p% (%v / %m)")
        self.lbl_progress = QLabel("Hazır")
        self.lbl_progress.setMinimumWidth(220)
        self.lbl_progress.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prog_row.addWidget(self.progress_bar, 1)
        prog_row.addWidget(self.lbl_progress)
        f_layout.addLayout(prog_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_save_single = QPushButton("Seçili Fotoğrafı Tek Kaydet...")
        self.btn_save_single.clicked.connect(self.on_save_single)
        self.btn_save_single.setEnabled(False)

        self.btn_open_output = QPushButton("Çıktı Klasörünü Aç")
        self.btn_open_output.clicked.connect(self.on_open_output)
        self.btn_open_output.setEnabled(False)

        self.btn_show_report = QPushButton("Raporu Göster")
        self.btn_show_report.clicked.connect(self.on_show_report)
        self.btn_show_report.setEnabled(False)

        self.btn_cancel = QPushButton("Durdur")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.clicked.connect(self.on_cancel_task)
        self.btn_cancel.setVisible(False)

        self.btn_convert = QPushButton("Tümünü e-Okul Formatına Dönüştür")
        self.btn_convert.setObjectName("PrimaryBtn")
        self.btn_convert.clicked.connect(self.on_start_convert)
        self.btn_convert.setEnabled(False)

        btn_row.addWidget(self.btn_save_single)
        btn_row.addWidget(self.btn_open_output)
        btn_row.addWidget(self.btn_show_report)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_convert)
        f_layout.addLayout(btn_row)

        body_layout.addWidget(footer)
        root_layout.addWidget(body, 1)

        # ---- BOTTOM BRANDING / CREDIT BAR ----
        brand_bar = QFrame()
        brand_bar.setObjectName("BrandBar")
        brand_bar.setFixedHeight(34)
        b_layout = QHBoxLayout(brand_bar)
        b_layout.setContentsMargins(14, 3, 14, 3)
        b_layout.setSpacing(8)

        lbl_mini_logo = QLabel()
        lbl_mini_logo.setFixedSize(22, 22)
        lbl_mini_logo.setAlignment(Qt.AlignCenter)
        mini_pm = load_brand_logo_pixmap(22)
        if mini_pm is not None:
            lbl_mini_logo.setPixmap(mini_pm)
        b_layout.addWidget(lbl_mini_logo)

        lbl_school = QLabel("Elazığ Gazi Mesleki ve Teknik Anadolu Lisesi (Gazi MTAL)")
        lbl_school.setObjectName("BrandSchool")
        b_layout.addWidget(lbl_school)
        b_layout.addStretch()

        lbl_credit = QLabel("MKAVAKLI-2026 tarafından yapıldı")
        lbl_credit.setObjectName("BrandCredit")
        b_layout.addWidget(lbl_credit)
        root_layout.addWidget(brand_bar)

    # ---- DRAG & DROP ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
        if paths:
            self.load_paths(paths)

    # ---- SETTINGS HELPERS ----
    def current_settings(self) -> ConvertSettings:
        return ConvertSettings(
            width=self.spin_w.value(),
            height=self.spin_h.value(),
            dpi=self.spin_dpi.value(),
            min_kb=self.spin_min_kb.value(),
            max_kb=self.spin_max_kb.value(),
            crop_mode=self.cmb_crop.currentData(),
            naming_mode=self.cmb_naming.currentData(),
            preserve_subfolders=self.chk_subfolders.isChecked(),
            skip_blank_images=self.chk_skip_blank.isChecked(),
            save_report=self.chk_save_report.isChecked(),
        )

    def on_reset_defaults(self) -> None:
        self.spin_w.setValue(DEFAULT_WIDTH)
        self.spin_h.setValue(DEFAULT_HEIGHT)
        self.spin_min_kb.setValue(DEFAULT_MIN_KB)
        self.spin_max_kb.setValue(DEFAULT_MAX_KB)
        self.spin_dpi.setValue(DEFAULT_DPI)
        self.cmb_crop.setCurrentIndex(0)
        self.update_live_preview()

    # ---- LOADING FILES ----
    def on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Fotoğrafların Bulunduğu Klasörü Seçin"
        )
        if folder:
            self.load_paths([folder])

    def on_add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Öğrenci Fotoğraflarını Seçin",
            "",
            "Resim Dosyaları (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff)",
        )
        if files:
            self.load_paths(files)

    def on_browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Çıktı Klasörünü Seçin")
        if folder:
            self.edit_output.setText(folder)

    def on_clear_list(self) -> None:
        if self._is_busy():
            return
        self.items.clear()
        self.visible_indices.clear()
        self.table.setRowCount(0)
        self._clear_preview()
        self.lbl_stats.setText("Liste boş — klasör veya fotoğraf ekleyin.")
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.lbl_progress.setText("Hazır")
        self.btn_convert.setEnabled(False)
        self.btn_save_single.setEnabled(False)

    def load_paths(self, paths: List[str]) -> None:
        if self._is_busy():
            return

        # Suggest default output directory automatically if empty
        if not self.edit_output.text().strip():
            first = os.path.abspath(paths[0])
            base_dir = first if os.path.isdir(first) else os.path.dirname(first)
            self.edit_output.setText(os.path.join(base_dir, "eOkul_Hazir"))

        existing = {it.source_path for it in self.items}
        self._set_busy(True, "Fotoğraflar taranıyor...")
        self.progress_bar.setRange(0, 0)

        self.scan_worker = ScanWorker(
            paths=paths,
            include_subfolders=self.chk_subfolders.isChecked(),
            existing_paths=existing,
        )
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.finished_scan.connect(self._on_scan_finished)
        self.scan_worker.start()

    def _on_scan_progress(self, current: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)
            self.lbl_progress.setText(f"Taranıyor: {current} / {total}")

    def _on_scan_finished(self, new_items: List[QueueItem]) -> None:
        self.scan_worker = None
        self._set_busy(False, "Hazır")
        self.items.extend(new_items)
        self.refresh_table()

        if self.table.rowCount() > 0 and not self.table.selectedItems():
            self.table.selectRow(0)

        self.progress_bar.setRange(0, max(1, len(self.items)))
        self.progress_bar.setValue(0)
        self.lbl_progress.setText(f"{len(self.items)} fotoğraf yüklendi")

        if not new_items and not self.items:
            QMessageBox.information(
                self,
                "Fotoğraf Bulunamadı",
                "Seçilen konumda desteklenen bir resim dosyası bulunamadı.",
            )

    # ---- TABLE RENDERING ----
    def on_naming_changed(self) -> None:
        self.refresh_table()
        self.update_live_preview()

    def _update_stats_label(self) -> None:
        total = len(self.items)
        if total == 0:
            self.lbl_stats.setText("Liste boş — klasör veya fotoğraf ekleyin.")
            self.btn_convert.setEnabled(False)
            return

        fake_count = sum(1 for i in self.items if i.is_fake_jpg)
        blank_count = sum(1 for i in self.items if i.is_blank)
        ok_count = sum(1 for i in self.items if i.status_kind == "ok")
        err_count = sum(1 for i in self.items if i.status_kind == "error")

        parts = [f"Toplam: {total}"]
        if fake_count:
            parts.append(f"Sahte JPG (BMP): {fake_count}")
        if blank_count:
            parts.append(f"Boş (Beyaz): {blank_count}")
        if ok_count:
            parts.append(f"Hazır: {ok_count}")
        if err_count:
            parts.append(f"Hata: {err_count}")
        self.lbl_stats.setText("  |  ".join(parts))
        self.btn_convert.setEnabled(not self._is_busy())

    def refresh_table(self) -> None:
        filter_idx = self.cmb_filter.currentIndex()
        naming_mode = self.cmb_naming.currentData()

        selected_source = self._selected_source_path()

        self.visible_indices = []
        for idx, it in enumerate(self.items):
            if filter_idx == 1 and not it.is_blank:
                continue
            if filter_idx == 2 and not (it.is_blank or it.is_fake_jpg):
                continue
            if filter_idx == 3 and it.status_kind != "error":
                continue
            self.visible_indices.append(idx)

        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.visible_indices))

        reselect_row = -1
        for row, idx in enumerate(self.visible_indices):
            it = self.items[idx]
            if it.source_path == selected_source:
                reselect_row = row
            self._populate_row(row, idx, it, naming_mode)

        self.table.setUpdatesEnabled(True)
        self._update_stats_label()

        if reselect_row >= 0:
            self.table.selectRow(reselect_row)

    def _populate_row(
        self, row: int, real_idx: int, it: QueueItem, naming_mode: str
    ) -> None:
        target_fn = compute_target_filename(it.filename, naming_mode)
        fmt_label = f"{it.real_format}*" if it.is_fake_jpg else it.real_format
        orig_info = (
            f"{fmt_label} | {it.width}×{it.height} | {bytes_to_kb_str(it.file_size_bytes)}"
            if it.width > 0
            else "Hatalı dosya"
        )

        cells = [
            str(real_idx + 1),
            it.rel_folder or "(Ana Klasör)",
            it.filename,
            orig_info,
            target_fn,
            it.status_text,
        ]
        for col, text in enumerate(cells):
            cell = QTableWidgetItem(text)
            if col == 0:
                cell.setTextAlignment(Qt.AlignCenter)
            if col == 5:
                cell.setTextAlignment(Qt.AlignCenter)
                self._style_status_cell(cell, it.status_kind)
            self.table.setItem(row, col, cell)

    @staticmethod
    def _style_status_cell(cell: QTableWidgetItem, kind: str) -> None:
        if kind == "ok":
            cell.setForeground(QColor("#065F46"))
            cell.setBackground(QColor("#D1FAE5"))
        elif kind == "warn":
            cell.setForeground(QColor("#92400E"))
            cell.setBackground(QColor("#FEF3C7"))
        elif kind == "skipped":
            cell.setForeground(QColor("#475569"))
            cell.setBackground(QColor("#E2E8F0"))
        elif kind == "error":
            cell.setForeground(QColor("#991B1B"))
            cell.setBackground(QColor("#FEE2E2"))
        else:
            cell.setForeground(QColor("#334155"))

    # ---- LIVE PREVIEW ----
    def _selected_source_path(self) -> Optional[str]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        if 0 <= r < len(self.visible_indices):
            return self.items[self.visible_indices[r]].source_path
        return None

    def _selected_item(self) -> Optional[QueueItem]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        if 0 <= r < len(self.visible_indices):
            return self.items[self.visible_indices[r]]
        return None

    def _clear_preview(self) -> None:
        self._preview_cache_path = None
        self._preview_cache_rgb = None
        self._preview_cache_face = None
        self.lbl_before_img.setPixmap(QPixmap())
        self.lbl_before_img.setText("Fotoğraf seçin")
        self.lbl_after_img.setPixmap(QPixmap())
        self.lbl_after_img.setText("Önizleme")
        self.lbl_before_meta.setText("—")
        self.lbl_after_meta.setText("—")

    def on_selection_changed(self) -> None:
        it = self._selected_item()
        self.btn_save_single.setEnabled(it is not None and not self._is_busy())
        self.update_live_preview()

    def update_live_preview(self) -> None:
        it = self._selected_item()
        if it is None:
            self._clear_preview()
            return

        if it.error:
            self._clear_preview()
            self.lbl_before_meta.setText(f"Hata: {it.error}")
            return

        # Cache decoded image & face detection for snappy setting tweaks
        if self._preview_cache_path != it.source_path:
            try:
                rgb, _, _ = open_normalized_rgb(it.source_path)
                blank = is_blank_image(rgb)
                face = None if blank else detect_largest_face(rgb)
                self._preview_cache_path = it.source_path
                self._preview_cache_rgb = rgb
                self._preview_cache_face = face
                self._preview_cache_blank = blank
            except Exception as exc:
                self._clear_preview()
                self.lbl_before_meta.setText(f"Okuma hatası: {exc}")
                return

        rgb = self._preview_cache_rgb
        face = self._preview_cache_face
        if rgb is None:
            return

        # Render BEFORE image (optionally with green face detection box)
        before_vis = rgb.copy()
        if face is not None and self.chk_show_face_box.isChecked():
            fx, fy, fw, fh = face
            draw = ImageDraw.Draw(before_vis)
            stroke = max(2, min(before_vis.width, before_vis.height) // 70)
            draw.rectangle(
                (fx, fy, fx + fw, fy + fh),
                outline=(16, 185, 129),
                width=stroke,
            )

        pm_before = pil_to_qpixmap(before_vis).scaled(
            self.lbl_before_img.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.lbl_before_img.setPixmap(pm_before)

        fmt_desc = (
            f"<b style='color:#B45309'>{it.real_format} (Sahte JPG!)</b>"
            if it.is_fake_jpg
            else f"<b>{it.real_format}</b>"
        )
        face_desc = (
            "<span style='color:#B45309'><b>Boş (Beyaz) Dosya</b></span>"
            if self._preview_cache_blank
            else (
                "<span style='color:#047857'>Yüz algılandı ✓</span>"
                if face is not None
                else "<span style='color:#64748B'>Yüz algılanmadı</span>"
            )
        )
        self.lbl_before_meta.setText(
            f"Format: {fmt_desc}<br>"
            f"Piksel: <b>{it.width}×{it.height}</b> | {bytes_to_kb_str(it.file_size_bytes)}<br>"
            f"DPI: {it.dpi[0]}×{it.dpi[1]} | {face_desc}"
        )

        # Compute live AFTER preview
        settings = self.current_settings()
        res = convert_single_image(
            source_path=it.source_path,
            settings=settings,
            write_disk=False,
            precomputed_face=face,
            use_precomputed_face=True,
        )
        if res.error or not res.jpeg_bytes:
            self.lbl_after_img.setPixmap(QPixmap())
            self.lbl_after_img.setText("Hata")
            self.lbl_after_meta.setText(f"Hata: {res.error}")
            return

        with Image.open(io.BytesIO(res.jpeg_bytes)) as after_im:
            pm_after = pil_to_qpixmap(after_im).scaled(
                self.lbl_after_img.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        self.lbl_after_img.setPixmap(pm_after)

        min_b = settings.min_kb * 1024
        max_b = settings.max_kb * 1024
        in_range = min_b <= res.output_size_bytes <= max_b
        kb_badge = (
            "<span style='color:#047857'><b>e-Okul Uygun ✓</b></span>"
            if in_range
            else "<span style='color:#DC2626'><b>Sınır Dışı!</b></span>"
        )
        pad_note = " (COM dolgulu)" if res.used_comment_padding else ""
        self.lbl_after_meta.setText(
            f"Format: <b style='color:#047857'>Gerçek JPEG</b><br>"
            f"Piksel: <b>{res.width}×{res.height}</b> | "
            f"<b>{bytes_to_kb_str(res.output_size_bytes)}</b>{pad_note}<br>"
            f"DPI: {res.dpi}×{res.dpi} | {kb_badge}"
        )

    # ---- SINGLE SAVE ----
    def on_save_single(self) -> None:
        it = self._selected_item()
        if it is None or self._is_busy():
            return

        settings = self.current_settings()
        suggested_name = compute_target_filename(it.filename, settings.naming_mode)
        start_dir = self.edit_output.text().strip() or os.path.dirname(it.source_path)
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "e-Okul Fotoğrafını Kaydet",
            os.path.join(start_dir, suggested_name),
            "JPEG Resmi (*.jpg)",
        )
        if not save_path:
            return

        res = convert_single_image(
            source_path=it.source_path,
            settings=settings,
            write_disk=False,
            precomputed_face=self._preview_cache_face
            if self._preview_cache_path == it.source_path
            else None,
            use_precomputed_face=(self._preview_cache_path == it.source_path),
        )
        if res.error or not res.jpeg_bytes:
            QMessageBox.critical(self, "Hata", f"Fotoğraf dönüştürülemedi:\n{res.error}")
            return

        try:
            with open(save_path, "wb") as f:
                f.write(res.jpeg_bytes)
            QMessageBox.information(
                self,
                "Kaydedildi",
                f"Fotoğraf e-Okul formatında kaydedildi:\n{save_path}\n\n"
                f"Boyut: {res.width}×{res.height} px | {bytes_to_kb_str(res.output_size_bytes)} | {res.dpi} DPI",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Kayıt Hatası", str(exc))

    # ---- BATCH CONVERSION ----
    def on_start_convert(self) -> None:
        if self._is_busy() or not self.items:
            return

        out_dir = self.edit_output.text().strip()
        if not out_dir:
            QMessageBox.warning(
                self, "Çıktı Klasörü Gerekli", "Lütfen bir çıktı klasörü seçin."
            )
            return

        settings = self.current_settings()
        if settings.min_kb > settings.max_kb:
            QMessageBox.warning(
                self,
                "Geçersiz KB Aralığı",
                "Minimum KB değeri maksimum KB değerinden büyük olamaz.",
            )
            return

        self._set_busy(True, "Dönüştürülüyor...")
        self.progress_bar.setRange(0, len(self.items))
        self.progress_bar.setValue(0)
        self.btn_cancel.setVisible(True)

        self.convert_worker = ConvertWorker(
            items=list(self.items),
            settings=settings,
            output_dir=out_dir,
        )
        self.convert_worker.row_updated.connect(self._on_convert_row_updated)
        self.convert_worker.progress.connect(self._on_convert_progress)
        self.convert_worker.finished_convert.connect(self._on_convert_finished)
        self.convert_worker.start()

    def _on_convert_row_updated(self, real_idx: int, res) -> None:
        it = self.items[real_idx]
        if res.error:
            it.status_text = f"Hata: {res.error[:24]}"
            it.status_kind = "error"
        elif res.skipped:
            it.status_text = "Atlandı (Boş)"
            it.status_kind = "skipped"
        else:
            it.converted_size = res.output_size_bytes
            it.converted_path = res.target_path
            kb = bytes_to_kb_str(res.output_size_bytes)
            if res.is_blank:
                it.status_text = f"Boş / Hazır ({kb})"
                it.status_kind = "warn"
            else:
                it.status_text = f"Hazır ({kb})"
                it.status_kind = "ok"

        # Update table cell if currently visible
        try:
            vis_row = self.visible_indices.index(real_idx)
        except ValueError:
            return

        cell = self.table.item(vis_row, 5)
        if cell is not None:
            cell.setText(it.status_text)
            self._style_status_cell(cell, it.status_kind)
        if res.target_filename:
            fn_cell = self.table.item(vis_row, 4)
            if fn_cell is not None:
                fn_cell.setText(res.target_filename)

    def _on_convert_progress(self, done: int, total: int, filename: str) -> None:
        self.progress_bar.setValue(done)
        self.lbl_progress.setText(f"{done} / {total} — {filename[:24]}")

    def _on_convert_finished(self, summary: dict) -> None:
        self.convert_worker = None
        self.btn_cancel.setVisible(False)
        self._set_busy(False, "Tamamlandı")
        self._update_stats_label()

        self.last_output_dir = summary.get("output_dir")
        self.last_report_path = summary.get("report_path")
        self.btn_open_output.setEnabled(bool(self.last_output_dir))
        self.btn_show_report.setEnabled(
            bool(self.last_report_path and os.path.exists(self.last_report_path))
        )

        if summary.get("cancelled"):
            self.lbl_progress.setText("İşlem kullanıcı tarafından durduruldu")
            QMessageBox.information(
                self,
                "Durduruldu",
                f"İşlem durduruldu.\nDönüştürülen: {summary['ok']}",
            )
            return

        blanks = summary.get("blanks", [])
        msg = (
            f"Dönüştürme işlemi başarıyla tamamlandı!\n\n"
            f"• Hazırlanan fotoğraf : {summary['ok']}\n"
            f"• Atlanan boş dosya   : {summary['skipped']}\n"
            f"• Boş (beyaz) tespit  : {len(blanks)}\n"
            f"• Hatalı dosya        : {summary['errors']}\n\n"
            f"Çıktı klasörü:\n{summary['output_dir']}"
        )
        if self.last_report_path:
            msg += f"\n\nRapor dosyası:\n{self.last_report_path}"

        QMessageBox.information(self, "İşlem Tamamlandı", msg)

    def on_cancel_task(self) -> None:
        if self.convert_worker and self.convert_worker.isRunning():
            self.convert_worker.cancel()
            self.lbl_progress.setText("Durduruluyor...")

    def on_open_output(self) -> None:
        target = self.last_output_dir or self.edit_output.text().strip()
        if target and os.path.isdir(target):
            if hasattr(os, "startfile"):
                os.startfile(target)
            else:
                import subprocess

                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, target])

    def on_show_report(self) -> None:
        if self.last_report_path and os.path.exists(self.last_report_path):
            with open(self.last_report_path, "r", encoding="utf-8-sig") as f:
                content = f.read()
            dlg = ReportDialog("e-Okul Dönüştürme Raporu", content, self)
            dlg.exec_()

    def _is_busy(self) -> bool:
        return (self.scan_worker is not None and self.scan_worker.isRunning()) or (
            self.convert_worker is not None and self.convert_worker.isRunning()
        )

    def _set_busy(self, busy: bool, status: str) -> None:
        self.lbl_progress.setText(status)
        for w in (
            self.btn_add_folder,
            self.btn_add_files,
            self.btn_clear,
            self.btn_browse_out,
            self.btn_convert,
            self.btn_save_single,
            self.cmb_crop,
            self.cmb_naming,
            self.chk_subfolders,
            self.chk_skip_blank,
        ):
            w.setEnabled(not busy)
        if not busy:
            self.btn_convert.setEnabled(len(self.items) > 0)
            self.btn_save_single.setEnabled(self._selected_item() is not None)


def _run_self_test(result_path: str, sample_path: Optional[str] = None) -> int:
    """Headless self-test invoked via --self-test <out.json> [sample.jpg] to verify bundled .exe."""
    import json
    import tempfile
    from eokul_core import get_face_cascade

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.path.isdir(r"C:\Windows\Fonts"):
        os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    win = MainWindow()

    cascade = get_face_cascade()
    icon_png = resource_path(os.path.join("assets", "app_icon.png"))
    icon_ico = resource_path(os.path.join("assets", "app_icon.ico"))
    logo_png = resource_path(os.path.join("assets", "gazimtal_logo.png"))

    report = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "meipass": getattr(sys, "_MEIPASS", None),
        "cascade_loaded": bool(cascade is not None and not cascade.empty()),
        "icon_png_exists": os.path.isfile(icon_png),
        "icon_ico_exists": os.path.isfile(icon_ico),
        "logo_png_exists": os.path.isfile(logo_png),
        "header_logo_loaded": bool(
            win.lbl_header_logo.pixmap() is not None
            and not win.lbl_header_logo.pixmap().isNull()
        ),
        "window_title": win.windowTitle(),
    }

    # Test image conversion pipeline inside the runtime environment
    temp_sample: Optional[str] = None
    target_sample = (
        sample_path if (sample_path and os.path.isfile(sample_path)) else None
    )
    if target_sample is None:
        fd, temp_sample = tempfile.mkstemp(prefix="eokul_selftest_", suffix=".png")
        os.close(fd)
        synth = Image.new("RGB", (400, 500), (220, 232, 245))
        draw = ImageDraw.Draw(synth)
        draw.ellipse((110, 90, 290, 290), fill=(215, 175, 145))
        draw.rectangle((90, 300, 310, 499), fill=(30, 58, 95))
        synth.save(temp_sample, format="PNG")
        target_sample = temp_sample

    try:
        res = convert_single_image(target_sample, ConvertSettings(), write_disk=False)
        report["sample_ok"] = (
            res.error is None
            and res.jpeg_bytes is not None
            and res.jpeg_bytes[:4] == b"\xff\xd8\xff\xe0"
            and 20480 <= res.output_size_bytes <= 153600
        )
        report["sample_size"] = res.output_size_bytes
    finally:
        if temp_sample and os.path.exists(temp_sample):
            try:
                os.remove(temp_sample)
            except OSError:
                pass

    win.close()
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    ok = (
        report["cascade_loaded"]
        and report["logo_png_exists"]
        and report["header_logo_loaded"]
        and report.get("sample_ok", False)
    )
    return 0 if ok else 2


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        sample_arg = sys.argv[3] if len(sys.argv) >= 4 else None
        sys.exit(_run_self_test(sys.argv[2], sample_arg))

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
