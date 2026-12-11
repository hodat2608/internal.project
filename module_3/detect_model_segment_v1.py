import sys
import os
import glob
import time
import cv2
import json
import root_path
import numpy as np
from collections import Counter
from PyQt5.QtWidgets import (
    QApplication, QWidget, QPushButton, QLabel, QFileDialog,
    QVBoxLayout, QHBoxLayout, QLineEdit, QMessageBox, QTabWidget,
    QScrollArea, QFrame, QComboBox, QDoubleSpinBox, QSpinBox,
    QGridLayout, QGroupBox, QSizePolicy, QTableWidget,
    QTableWidgetItem, QHeaderView, QSplitter,
    QMainWindow, QProgressBar, QToolBar
)
from PyQt5.QtGui import QPixmap, QImage, QColor, QFont, QPalette
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QSize
from ultralytics import YOLO
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from skimage.morphology import skeletonize
from skimage.transform import resize

# ══════════════════════════════════════════════════════════════
#  LIGHT THEME STYLESHEET
# ══════════════════════════════════════════════════════════════
LIGHT_STYLE = """
* {
    font-family: 'Segoe UI', sans-serif;
    font-size: 12px;
    color: #1a1a2e;
}
QMainWindow, QWidget { background-color: #f5f6fa; }

/* ── TOOLBAR ── */
QToolBar {
    background: #ffffff;
    border-bottom: 1px solid #dde1e7;
    spacing: 4px;
    padding: 3px 8px;
    min-height: 36px;
    max-height: 36px;
}
QToolBar QLabel {
    font-size: 11px;
    color: #555e6d;
    padding: 0 2px;
    background: transparent;
    border: none;
}
QToolBar QLineEdit {
    background: #f0f2f5;
    border: 1px solid #dde1e7;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 11px;
    min-width: 200px;
    max-height: 24px;
    min-height: 24px;
}
QToolBar QLineEdit:focus { border-color: #2563eb; }
QToolBar QComboBox {
    background: #f0f2f5;
    border: 1px solid #dde1e7;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    max-height: 24px;
    min-height: 24px;
    min-width: 88px;
}
QToolBar QComboBox::drop-down { border: none; width: 16px; }
QToolBar QComboBox::down-arrow {
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid #555e6d;
    margin-right: 4px;
}
QToolBar QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #dde1e7;
    selection-background-color: #dbeafe;
    color: #1a1a2e;
}

/* ── BUTTONS ── */
QPushButton {
    background: #ffffff;
    color: #374151;
    border: 1px solid #dde1e7;
    border-radius: 4px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11px;
    min-height: 24px;
    max-height: 24px;
}
QPushButton:hover { background: #eff6ff; border-color: #2563eb; color: #2563eb; }
QPushButton:pressed { background: #dbeafe; }
QPushButton:disabled { color: #9ca3af; background: #f3f4f6; border-color: #e5e7eb; }

QPushButton#btn_primary {
    background: #2563eb; color: #ffffff; border: none;
    padding: 4px 12px;
}
QPushButton#btn_primary:hover { background: #1d4ed8; color: #ffffff; border: none; }
QPushButton#btn_primary:disabled { background: #93c5fd; color:#fff; }

QPushButton#btn_success {
    background: #16a34a; color: #ffffff; border: none;
}
QPushButton#btn_success:hover { background: #15803d; color: #ffffff; border: none; }

QPushButton#btn_nav {
    background: #f0f2f5;
    border: 1px solid #dde1e7;
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 700;
    min-width: 28px;
    max-width: 28px;
    min-height: 24px;
    max-height: 24px;
}
QPushButton#btn_nav:hover { background: #dbeafe; border-color: #2563eb; color: #2563eb; }

/* ── TABS ── */
QTabWidget::pane { border: none; background: #f5f6fa; margin-top: 0px; }
QTabBar::tab {
    background: #eef0f4;
    color: #6b7280;
    padding: 7px 20px;
    border: 1px solid #dde1e7;
    border-bottom: none;
    border-radius: 5px 5px 0 0;
    font-weight: 600;
    font-size: 12px;
    margin-right: 2px;
}
QTabBar::tab:selected { background: #ffffff; color: #2563eb; border-bottom: 2px solid #2563eb; }
QTabBar::tab:hover:!selected { background: #e5e7eb; color: #374151; }

/* ── TABLE ── */
QTableWidget {
    background: #ffffff;
    gridline-color: #f0f2f5;
    border: none;
    selection-background-color: #dbeafe;
    alternate-background-color: #f8fafc;
    outline: none;
}
QTableWidget::item { padding: 3px 8px; border: none; }
QTableWidget::item:selected { background: #dbeafe; color: #1d4ed8; }
QHeaderView::section {
    background: #f8fafc;
    color: #6b7280;
    border: none;
    border-bottom: 2px solid #e5e7eb;
    border-right: 1px solid #f0f2f5;
    padding: 5px 8px;
    font-weight: 700;
    font-size: 10px;
    letter-spacing: 0.3px;
    text-transform: uppercase;
}

/* ── GROUPBOX ── */
QGroupBox {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 6px;
    margin-top: 10px;
    padding: 6px 10px 6px 10px;
    font-weight: 700;
    font-size: 11px;
    color: #6b7280;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px; top: -7px;
    padding: 0 6px;
    background: #ffffff;
    color: #2563eb;
}

/* ── SPINBOX / COMBO (Options tab) ── */
QDoubleSpinBox, QSpinBox {
    background: #ffffff;
    border: 1px solid #dde1e7;
    border-radius: 4px;
    padding: 3px 5px;
    font-size: 11px;
    max-height: 22px;
}
QDoubleSpinBox:focus, QSpinBox:focus { border-color: #2563eb; }

/* ── SCROLL ── */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: #f0f2f5; width: 6px; border-radius: 3px; }
QScrollBar::handle:vertical { background: #cbd5e1; border-radius: 3px; min-height: 20px; }
QScrollBar::handle:vertical:hover { background: #2563eb; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

/* ── PROGRESS ── */
QProgressBar {
    background: #e5e7eb; border-radius: 3px;
    height: 4px; text-align: center; color: transparent; border: none;
}
QProgressBar::chunk { background: #2563eb; border-radius: 3px; }

/* ── STATUS BAR ── */
QStatusBar {
    background: #ffffff; color: #6b7280;
    border-top: 1px solid #e5e7eb; font-size: 11px; padding: 2px 8px;
}
"""


# ══════════════════════════════════════════════════════════════
#  DETECT WORKER
# ══════════════════════════════════════════════════════════════
class DetectWorker(QThread):
    finished = pyqtSignal(object, float)
    error    = pyqtSignal(str)

    def __init__(self, model, img_path, conf):
        super().__init__()
        self.model = model; self.img_path = img_path; self.conf = conf

    def run(self):
        try:
            t0 = time.time()
            results = self.model(self.img_path, imgsz=640, task="segment", conf=self.conf)
            self.finished.emit(results[0], (time.time() - t0) * 1000)
        except Exception as e:
            self.error.emit(str(e))


# ══════════════════════════════════════════════════════════════
#  IMAGE VIEWER
# ══════════════════════════════════════════════════════════════
class ImageViewer(QLabel):
    """
    Hiển thị ảnh giữ tỉ lệ mà không gây vòng lặp resize vô hạn.
    Trick: override sizeHint() trả về giá trị nhỏ cố định để layout
    không bao giờ bị 'kéo' bởi nội dung pixmap bên trong label.
    """
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        # Expanding để lấp đầy không gian CÒN LẠI, nhưng sizeHint nhỏ
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # QUAN TRỌNG: tắt scaled contents, tự vẽ thủ công trong _redraw
        self.setScaledContents(False)
        self.setMinimumSize(200, 150)
        self.setStyleSheet("""
            background: #f0f2f5; border-radius: 6px;
            color: #9ca3af; font-size: 13px;
        """)
        self.setText("📂  Chọn thư mục ảnh để bắt đầu")
        self._pixmap = None

    # Override sizeHint để layout KHÔNG bao giờ dùng kích thước pixmap
    def sizeHint(self):
        from PyQt5.QtCore import QSize
        return QSize(400, 300)

    def minimumSizeHint(self):
        from PyQt5.QtCore import QSize
        return QSize(200, 150)

    def setPixmapKeepAspect(self, pixmap):
        self._pixmap = pixmap
        self.setText("")   # xóa placeholder text
        self._redraw()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._redraw()

    def _redraw(self):
        if self._pixmap and not self._pixmap.isNull():
            # Scale theo kích thước HIỆN TẠI của widget (không trigger resize)
            scaled = self._pixmap.scaled(
                self.width(), self.height(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation
            )
            # Dùng QLabel.setPixmap chuẩn — vì sizeHint đã bị override
            # label sẽ không yêu cầu layout thay đổi kích thước
            super().setPixmap(scaled)


# ══════════════════════════════════════════════════════════════
#  RESULT TABLE
# ══════════════════════════════════════════════════════════════
class ResultTable(QTableWidget):
    COLS = ["#", "Nhãn", "Conf", "W", "H", "Area px²", "Length mm", "Status"]

    def __init__(self):
        super().__init__()
        self.setColumnCount(len(self.COLS))
        self.setHorizontalHeaderLabels(self.COLS)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.verticalHeader().setVisible(False)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)

    def populate(self, rows):
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            vals = [
                str(row.get("id", "")),  str(row.get("label", "")),
                f"{row.get('conf',0):.2f}",  str(row.get("w", "")),
                str(row.get("h", "")),        f"{row.get('area',0):.0f}",
                f"{row.get('length_mm',0):.3f}", row.get("status", ""),
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter)
                if c == 7:
                    f = QFont(); f.setBold(True); item.setFont(f)
                    if val == "OK":
                        item.setForeground(QColor("#16a34a"))
                        item.setBackground(QColor("#f0fdf4"))
                    else:
                        item.setForeground(QColor("#dc2626"))
                        item.setBackground(QColor("#fef2f2"))
                self.setItem(r, c, item)
            self.setRowHeight(r, 26)


# ══════════════════════════════════════════════════════════════
#  CLASS THRESHOLD WIDGET
# ══════════════════════════════════════════════════════════════
class ClassThresholdWidget(QFrame):
    def __init__(self, class_name, class_id):
        super().__init__()
        self.class_name = class_name
        self.setStyleSheet("QFrame { background:#ffffff; border:1px solid #e5e7eb; border-radius:6px; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 10)
        outer.setSpacing(7)

        # Header
        hdr = QHBoxLayout()
        dot = QLabel("●")
        dot.setStyleSheet("color:#2563eb; font-size:9px; background:transparent; border:none;")
        name_lbl = QLabel(class_name)
        name_lbl.setStyleSheet("font-weight:700; font-size:12px; color:#1a1a2e; background:transparent; border:none;")
        id_lbl = QLabel(f"ID {class_id}")
        id_lbl.setStyleSheet("font-size:10px; color:#6b7280; background:#f0f2f5; border:1px solid #e5e7eb; border-radius:3px; padding:1px 5px;")
        hdr.addWidget(dot); hdr.addSpacing(4); hdr.addWidget(name_lbl)
        hdr.addStretch(); hdr.addWidget(id_lbl)
        outer.addLayout(hdr)

        div = QFrame(); div.setFrameShape(QFrame.HLine)
        div.setStyleSheet("background:#f0f2f5; border:none; max-height:1px;")
        outer.addWidget(div)

        # Grid
        grid = QGridLayout(); grid.setSpacing(5)

        def lbl(t):
            l = QLabel(t)
            l.setStyleSheet("color:#6b7280; font-size:10px; background:transparent; border:none;")
            return l

        def ispin(lo, hi, val, suf=""):
            s = QSpinBox(); s.setRange(lo,hi); s.setValue(val)
            if suf: s.setSuffix(suf)
            s.setMaximumHeight(22); return s

        def dspin(lo, hi, val, dec=2, suf=""):
            s = QDoubleSpinBox(); s.setRange(lo,hi); s.setValue(val); s.setDecimals(dec)
            if suf: s.setSuffix(suf)
            s.setMaximumHeight(22); return s

        self.conf_s    = dspin(0.01, 1.0, 0.50, 2)
        self.w_min_s   = ispin(0, 9999, 0, " px")
        self.w_max_s   = ispin(0, 9999, 9999, " px")
        self.h_min_s   = ispin(0, 9999, 0, " px")
        self.h_max_s   = ispin(0, 9999, 9999, " px")
        self.cnt_min_s = ispin(0, 999, 0)
        self.cnt_max_s = ispin(0, 999, 999)
        self.area_min_s= ispin(0, 999999999, 0)
        self.area_max_s= ispin(0, 999999999, 999999999)

        items = [
            lbl("Confidence"), self.conf_s,
            lbl("W min"),      self.w_min_s,
            lbl("W max"),      self.w_max_s,
            lbl("H min"),      self.h_min_s,
            lbl("H max"),      self.h_max_s,
            lbl("Count min"),  self.cnt_min_s,
            lbl("Count max"),  self.cnt_max_s,
            lbl("Area min"),   self.area_min_s,
            lbl("Area max"),   self.area_max_s,
        ]
        for i in range(0, len(items), 6):
            row_items = items[i:i+6]
            r = i // 6
            for ci in range(0, len(row_items), 2):
                grid.addWidget(row_items[ci],   r, ci,     Qt.AlignRight | Qt.AlignVCenter)
                grid.addWidget(row_items[ci+1], r, ci + 1)

        outer.addLayout(grid)

    def get_thresholds(self):
        return {
            "conf":      self.conf_s.value(),
            "w_min":     self.w_min_s.value(), "w_max": self.w_max_s.value(),
            "h_min":     self.h_min_s.value(), "h_max": self.h_max_s.value(),
            "count_min": self.cnt_min_s.value(), "count_max": self.cnt_max_s.value(),
            "area_min":  self.area_min_s.value(), "area_max": self.area_max_s.value(),
        }

    def reset(self):
        self.conf_s.setValue(0.5)
        self.w_min_s.setValue(0);    self.w_max_s.setValue(9999)
        self.h_min_s.setValue(0);    self.h_max_s.setValue(9999)
        self.cnt_min_s.setValue(0);  self.cnt_max_s.setValue(999)
        self.area_min_s.setValue(0); self.area_max_s.setValue(999999999)


# ══════════════════════════════════════════════════════════════
#  OPTIONS TAB
# ══════════════════════════════════════════════════════════════
class OptionTab(QWidget):
    def __init__(self):
        super().__init__()
        self.class_widgets = {}
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        top = QHBoxLayout()
        self.lbl_info = QLabel("Chưa load model")
        self.lbl_info.setStyleSheet("color:#6b7280; font-size:11px;")
        btn_reset = QPushButton("↺ Reset")
        btn_reset.clicked.connect(self._reset)
        btn_save = QPushButton("💾 Lưu JSON")
        btn_save.setObjectName("btn_primary")
        btn_save.clicked.connect(self._save)
        top.addWidget(self.lbl_info); top.addStretch()
        top.addWidget(btn_reset); top.addWidget(btn_save)
        outer.addLayout(top)

        calib = QGroupBox("Hiệu chỉnh (Calibration)")
        cl = QHBoxLayout(calib)
        cl.setContentsMargins(10, 10, 10, 6); cl.setSpacing(8)

        def mk(t):
            l = QLabel(t); l.setStyleSheet("color:#6b7280; font-size:11px;"); return l

        self.mm_per_pixel = QDoubleSpinBox()
        self.mm_per_pixel.setRange(0.0001, 10); self.mm_per_pixel.setValue(0.0092)
        self.mm_per_pixel.setDecimals(4); self.mm_per_pixel.setSuffix(" mm/px")
        self.mm_per_pixel.setMaximumHeight(24)

        self.orig_w = QSpinBox(); self.orig_w.setRange(1,99999); self.orig_w.setValue(1156)
        self.orig_w.setMaximumHeight(24)
        self.orig_h = QSpinBox(); self.orig_h.setRange(1,99999); self.orig_h.setValue(1448)
        self.orig_h.setMaximumHeight(24)

        cl.addWidget(mk("mm/pixel:")); cl.addWidget(self.mm_per_pixel)
        cl.addSpacing(16)
        cl.addWidget(mk("Ảnh gốc W:")); cl.addWidget(self.orig_w)
        cl.addWidget(mk("H:")); cl.addWidget(self.orig_h)
        cl.addStretch()
        outer.addWidget(calib)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._sw = QWidget(); self._sw.setStyleSheet("background:transparent;")
        self._sl = QVBoxLayout(self._sw)
        self._sl.setSpacing(6); self._sl.setContentsMargins(0, 0, 6, 0)
        self._sl.addStretch()
        self.scroll.setWidget(self._sw)
        outer.addWidget(self.scroll)

    def update_classes(self, names_dict, model_path):
        for w in self.class_widgets.values(): w.deleteLater()
        self.class_widgets.clear()
        it = self._sl.takeAt(self._sl.count() - 1)
        if it: del it
        self.lbl_info.setText(f"🤖  {os.path.basename(model_path)}  ·  {len(names_dict)} nhãn")
        for cid, cname in names_dict.items():
            w = ClassThresholdWidget(cname, cid)
            self.class_widgets[cname] = w
            self._sl.addWidget(w)
        self._sl.addStretch()

    def get_thresholds(self):
        return {n: w.get_thresholds() for n, w in self.class_widgets.items()}

    def _reset(self):
        for w in self.class_widgets.values(): w.reset()

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Lưu cấu hình", "threshold_config.json", "JSON (*.json)")
        if path:
            data = {
                "mm_per_pixel": self.mm_per_pixel.value(),
                "orig_w": self.orig_w.value(), "orig_h": self.orig_h.value(),
                "thresholds": self.get_thresholds(),
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            QMessageBox.information(self, "Đã lưu", f"Lưu thành công:\n{path}")


# ══════════════════════════════════════════════════════════════
#  VERTICAL SEPARATOR FOR TOOLBAR
# ══════════════════════════════════════════════════════════════
class VSep(QFrame):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.VLine)
        self.setFixedWidth(1)
        self.setFixedHeight(22)
        self.setStyleSheet("background:#dde1e7; border:none; margin: 0 3px;")


# ══════════════════════════════════════════════════════════════
#  MAIN WINDOW
# ══════════════════════════════════════════════════════════════
class YOLODetector(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YOLO Vision Inspector  v2.1")
        self.resize(1600, 960)
        self.model = None
        self.image_paths = []
        self.current_index = 0
        self.last_result = None
        self.detect_worker = None
        self._build_ui()
        self.statusBar().showMessage("Sẵn sàng  —  Load model và chọn thư mục ảnh để bắt đầu")

    # ── BUILD UI ──────────────────────────────────────────────

    def _build_ui(self):
        # ── SINGLE COMPACT TOOLBAR ──
        tb = QToolBar()
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setStyleSheet("QToolBar { min-height:38px; max-height:38px; }")
        self.addToolBar(Qt.TopToolBarArea, tb)

        # App title
        title = QLabel("  YOLO INSPECTOR  ")
        title.setStyleSheet(
            "font-weight:900; font-size:13px; color:#2563eb; "
            "letter-spacing:1.5px; background:transparent; border:none; padding-right:4px;"
        )
        tb.addWidget(title)
        tb.addWidget(VSep())

        # Model section
        tb.addWidget(self._lbl("Model:"))
        self.model_path_input = QLineEdit()
        self.model_path_input.setPlaceholderText("Chọn file .pt ...")
        self.model_path_input.setFixedHeight(24)
        tb.addWidget(self.model_path_input)

        btn_browse = QPushButton("📂")
        btn_browse.setFixedSize(26, 24)
        btn_browse.setToolTip("Browse model .pt")
        btn_browse.clicked.connect(self.browse_model)
        tb.addWidget(btn_browse)

        btn_load = QPushButton("⚡ Load")
        btn_load.setObjectName("btn_primary")
        btn_load.setFixedHeight(24)
        btn_load.clicked.connect(self.load_model)
        tb.addWidget(btn_load)
        tb.addWidget(VSep())

        # Folder section
        tb.addWidget(self._lbl("Định dạng:"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["*.png","*.jpg","*.jpeg","*.bmp","*.tiff","*.webp","Tất cả"])
        self.fmt_combo.setFixedHeight(24)
        tb.addWidget(self.fmt_combo)

        btn_folder = QPushButton("📁 Thư mục")
        btn_folder.setObjectName("btn_primary")
        btn_folder.setFixedHeight(24)
        btn_folder.clicked.connect(self.select_folder)
        tb.addWidget(btn_folder)

        self.lbl_folder = QLabel("  Chưa chọn")
        self.lbl_folder.setStyleSheet(
            "color:#9ca3af; font-size:11px; max-width:160px; "
            "background:transparent; border:none;"
        )
        tb.addWidget(self.lbl_folder)
        tb.addWidget(VSep())

        # Navigation
        self.btn_prev = QPushButton("◀")
        self.btn_prev.setObjectName("btn_nav")
        self.btn_prev.clicked.connect(self.prev_image)
        tb.addWidget(self.btn_prev)

        self.lbl_counter = QLabel(" 0/0 ")
        self.lbl_counter.setStyleSheet(
            "font-size:11px; color:#374151; font-weight:600; "
            "min-width:44px; text-align:center; background:transparent; border:none;"
        )
        self.lbl_counter.setAlignment(Qt.AlignCenter)
        tb.addWidget(self.lbl_counter)

        self.btn_next = QPushButton("▶")
        self.btn_next.setObjectName("btn_nav")
        self.btn_next.clicked.connect(self.next_image)
        tb.addWidget(self.btn_next)
        tb.addWidget(VSep())

        # Action buttons
        self.btn_detect = QPushButton("🔍 Detect")
        self.btn_detect.setObjectName("btn_primary")
        self.btn_detect.setFixedHeight(24)
        self.btn_detect.clicked.connect(self.detect_current_image)
        tb.addWidget(self.btn_detect)

        self.btn_skeleton = QPushButton("✂ Skeleton")
        self.btn_skeleton.setObjectName("btn_success")
        self.btn_skeleton.setFixedHeight(24)
        self.btn_skeleton.clicked.connect(self.cut_detected_objects)
        tb.addWidget(self.btn_skeleton)

        self.btn_all = QPushButton("⚡ Detect All")
        self.btn_all.setFixedHeight(24)
        self.btn_all.clicked.connect(self.detect_all_images)
        tb.addWidget(self.btn_all)
        tb.addWidget(VSep())

        self.lbl_time = QLabel("🕒 —")
        self.lbl_time.setStyleSheet(
            "font-size:11px; color:#6b7280; background:transparent; border:none;"
        )
        tb.addWidget(self.lbl_time)

        # Spacer
        sp = QWidget(); sp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(sp)

        self.progress = QProgressBar()
        self.progress.setFixedWidth(90); self.progress.setFixedHeight(5)
        self.progress.setVisible(False)
        tb.addWidget(self.progress)

        self.status_pill = QLabel("● Offline")
        self.status_pill.setStyleSheet(
            "color:#dc2626; font-size:11px; font-weight:600; "
            "background:#fef2f2; border:1px solid #fecaca; "
            "border-radius:8px; padding:2px 10px; margin-right:4px; "
            "background-color:#fef2f2;"
        )
        tb.addWidget(self.status_pill)

        # ── CENTRAL WIDGET ──
        central = QWidget(); central.setStyleSheet("background:#f5f6fa;")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs)

        # Tab 1
        detect_tab = QWidget(); detect_tab.setStyleSheet("background:#f5f6fa;")
        dt = QVBoxLayout(detect_tab)
        dt.setContentsMargins(8, 6, 8, 6); dt.setSpacing(0)
        self._build_detect_tab(dt)
        self.tabs.addTab(detect_tab, "🔍  Detect")

        # Tab 2
        self.option_tab = OptionTab()
        self.tabs.addTab(self.option_tab, "⚙️  Options")

    def _lbl(self, t):
        l = QLabel(t)
        l.setStyleSheet(
            "color:#6b7280; font-size:11px; font-weight:600; "
            "background:transparent; border:none;"
        )
        return l

    def _build_detect_tab(self, layout):
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setStyleSheet("""
            QSplitter::handle { background:#e5e7eb; }
            QSplitter::handle:hover { background:#2563eb; }
        """)

        # ── LEFT: Image ──
        img_frame = QFrame()
        img_frame.setStyleSheet("""
            QFrame { background:#ffffff; border:1px solid #e5e7eb; border-radius:8px; }
        """)
        il = QVBoxLayout(img_frame)
        il.setContentsMargins(6, 6, 6, 6)
        self.image_viewer = ImageViewer()
        il.addWidget(self.image_viewer)
        splitter.addWidget(img_frame)

        # ── RIGHT: Results ──
        result_frame = QFrame()
        result_frame.setStyleSheet("""
            QFrame { background:#ffffff; border:1px solid #e5e7eb; border-radius:8px; }
        """)
        result_frame.setMinimumWidth(340)
        result_frame.setMaximumWidth(480)
        rf = QVBoxLayout(result_frame)
        rf.setContentsMargins(10, 10, 10, 10)
        rf.setSpacing(8)

        # ── Overall badge ──
        ob = QHBoxLayout()
        lbl_t = QLabel("Kết quả kiểm tra")
        lbl_t.setStyleSheet("font-weight:700; font-size:13px; color:#374151;")
        self.lbl_overall = QLabel("—")
        self.lbl_overall.setAlignment(Qt.AlignCenter)
        self.lbl_overall.setFixedSize(72, 36)
        self.lbl_overall.setStyleSheet(
            "font-size:18px; font-weight:900; color:#9ca3af; "
            "background:#f3f4f6; border:2px solid #e5e7eb; border-radius:6px; letter-spacing:2px;"
        )
        ob.addWidget(lbl_t); ob.addStretch(); ob.addWidget(self.lbl_overall)
        rf.addLayout(ob)

        # Thin divider
        d = QFrame(); d.setFrameShape(QFrame.HLine)
        d.setStyleSheet("background:#f0f2f5; border:none; max-height:1px;")
        rf.addWidget(d)

        # Table — expands to fill space
        self.result_table = ResultTable()
        rf.addWidget(self.result_table, stretch=1)

        self.lbl_stats = QLabel("Chưa có dữ liệu")
        self.lbl_stats.setStyleSheet(
            "color:#9ca3af; font-size:10px; background:transparent;"
        )
        rf.addWidget(self.lbl_stats)

        splitter.addWidget(result_frame)
        # 72% image, 28% results  (for 1920px → ~1382 / ~538)
        splitter.setSizes([1140, 440])
        layout.addWidget(splitter, stretch=1)

    # ── MODEL ─────────────────────────────────────────────────

    def browse_model(self):
        p, _ = QFileDialog.getOpenFileName(self, "Chọn file .pt", "", "YOLO Model (*.pt)")
        if p: self.model_path_input.setText(p)

    def load_model(self):
        path = self.model_path_input.text().strip()
        if not path.endswith(".pt") or not os.path.exists(path):
            QMessageBox.critical(self, "Lỗi", "Vui lòng chọn file .pt hợp lệ."); return
        try:
            self.model = YOLO(path)
            names = self.model.names
            self.option_tab.update_classes(names, path)
            self._set_status(f"● {os.path.basename(path)}", True)
            self.statusBar().showMessage(
                f"✅  Model loaded — {len(names)} nhãn: {', '.join(names.values())}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Lỗi khi load model", str(e))

    # ── FOLDER ────────────────────────────────────────────────

    def select_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh")
        if not folder: return
        fmt = self.fmt_combo.currentText()
        exts = ["*.png","*.jpg","*.jpeg","*.bmp","*.tiff","*.webp"] if fmt == "Tất cả" else [fmt]
        paths = []
        for ext in exts:
            paths += glob.glob(os.path.join(folder, ext))
            paths += glob.glob(os.path.join(folder, ext.upper()))
        self.image_paths = sorted(set(paths))
        self.current_index = 0
        if not self.image_paths:
            QMessageBox.warning(self, "Không tìm thấy ảnh", f"Không có ảnh {fmt}."); return
        base = os.path.basename(folder)
        self.lbl_folder.setText(f"  📁 {base} ({len(self.image_paths)})")
        self._update_counter()
        self._show_path(self.image_paths[0])

    # ── IMAGE ─────────────────────────────────────────────────

    def _show_path(self, p):
        img = cv2.imread(p)
        if img is not None: self._show_cv(img)

    def _show_cv(self, img):
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qt = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)
        self.image_viewer.setPixmapKeepAspect(QPixmap.fromImage(qt))

    def _update_counter(self):
        n = len(self.image_paths)
        self.lbl_counter.setText(f" {self.current_index+1 if n else 0}/{n} ")

    def prev_image(self):
        if self.image_paths and self.current_index > 0:
            self.current_index -= 1; self._update_counter()
            self._show_path(self.image_paths[self.current_index]); self.last_result = None

    def next_image(self):
        if self.image_paths and self.current_index < len(self.image_paths) - 1:
            self.current_index += 1; self._update_counter()
            self._show_path(self.image_paths[self.current_index]); self.last_result = None

    # ── DETECT ────────────────────────────────────────────────

    def _min_conf(self):
        t = self.option_tab.get_thresholds()
        return min((v["conf"] for v in t.values()), default=0.1)

    def detect_current_image(self):
        if not self.model:
            QMessageBox.warning(self, "Chưa load model", "Vui lòng load model trước."); return
        if not self.image_paths:
            QMessageBox.warning(self, "Chưa chọn ảnh", "Hãy chọn thư mục ảnh."); return
        self.btn_detect.setEnabled(False); self.btn_detect.setText("⏳ Xử lý...")
        self.detect_worker = DetectWorker(
            self.model, self.image_paths[self.current_index], self._min_conf()
        )
        self.detect_worker.finished.connect(self._on_done)
        self.detect_worker.error.connect(self._on_err)
        self.detect_worker.start()

    def _on_done(self, result, ms):
        self.last_result = result
        self._show_cv(result.plot())
        self.lbl_time.setText(f"🕒 {ms:.0f}ms")
        self.btn_detect.setEnabled(True); self.btn_detect.setText("🔍 Detect")
        self._fill_table(result)
        n = len(result.boxes) if result.boxes else 0
        self.statusBar().showMessage(f"✅  Detect xong — {ms:.0f} ms — {n} objects")

    def _on_err(self, msg):
        self.btn_detect.setEnabled(True); self.btn_detect.setText("🔍 Detect")
        QMessageBox.critical(self, "Lỗi detect", msg)

    def _fill_table(self, result):
        thresholds = self.option_tab.get_thresholds()
        names      = result.names
        opt        = self.option_tab
        orig_w, orig_h = opt.orig_w.value(), opt.orig_h.value()
        mm_px      = opt.mm_per_pixel.value()
        masks_data = result.masks.data.cpu().numpy() if result.masks is not None else None
        rows = []; any_ng = False

        if result.boxes is not None:
            for i, box in enumerate(result.boxes):
                cls_id   = int(box.cls[0])
                cls_name = names[cls_id]
                conf     = float(box.conf[0])
                x1,y1,x2,y2 = box.xyxy[0].tolist()
                bw, bh   = x2-x1, y2-y1
                area = length_mm = 0.0
                if masks_data is not None and i < len(masks_data):
                    rm      = resize(masks_data[i], (orig_h, orig_w), order=0, preserve_range=True).astype(bool)
                    area    = float(np.count_nonzero(rm))
                    length_mm = np.count_nonzero(skeletonize(rm)) * mm_px

                t = thresholds.get(cls_name, {})
                status = "OK"
                if t:
                    if conf < t.get("conf", 0): status = "NG"
                    if not (t.get("w_min",0) <= bw <= t.get("w_max",9999)): status = "NG"
                    if not (t.get("h_min",0) <= bh <= t.get("h_max",9999)): status = "NG"
                    if not (t.get("area_min",0) <= area <= t.get("area_max",1e18)): status = "NG"
                if status == "NG": any_ng = True

                rows.append({"id":i,"label":cls_name,"conf":conf,
                             "w":int(bw),"h":int(bh),"area":area,
                             "length_mm":length_mm,"status":status})

            cnt = Counter(r["label"] for r in rows)
            for cname, c in cnt.items():
                t = thresholds.get(cname, {})
                if t and not (t.get("count_min",0) <= c <= t.get("count_max",999)):
                    for r in rows:
                        if r["label"] == cname: r["status"] = "NG"; any_ng = True

        self.result_table.populate(rows)
        ok_n = sum(1 for r in rows if r["status"] == "OK")
        ng_n = sum(1 for r in rows if r["status"] == "NG")
        self.lbl_stats.setText(f"Tổng: {len(rows)}  ·  ✅ OK: {ok_n}  ·  ❌ NG: {ng_n}")

        if any_ng:
            self.lbl_overall.setText("NG")
            self.lbl_overall.setStyleSheet(
                "font-size:18px; font-weight:900; color:#dc2626; "
                "background:#fef2f2; border:2px solid #fca5a5; border-radius:6px; letter-spacing:2px;"
            )
        else:
            self.lbl_overall.setText("OK")
            self.lbl_overall.setStyleSheet(
                "font-size:18px; font-weight:900; color:#16a34a; "
                "background:#f0fdf4; border:2px solid #86efac; border-radius:6px; letter-spacing:2px;"
            )

    # ── DETECT ALL ────────────────────────────────────────────

    def detect_all_images(self):
        if not self.model or not self.image_paths:
            QMessageBox.warning(self, "Lỗi", "Load model và chọn thư mục trước."); return
        self.progress.setMaximum(len(self.image_paths)); self.progress.setVisible(True)
        conf = self._min_conf(); ok_n = ng_n = 0
        for idx, path in enumerate(self.image_paths):
            self.progress.setValue(idx + 1); QApplication.processEvents()
            try:
                r  = self.model(path, imgsz=640, task="segment", conf=conf)[0]
                t  = self.option_tab.get_thresholds()
                ng = any(
                    float(b.conf[0]) < t.get(r.names[int(b.cls[0])], {}).get("conf", 0)
                    for b in (r.boxes or [])
                )
                if ng: ng_n += 1
                else:  ok_n += 1
            except Exception: ng_n += 1
        self.progress.setVisible(False)
        QMessageBox.information(
            self, "Detect All hoàn tất",
            f"Tổng: {len(self.image_paths)}  |  ✅ OK: {ok_n}  |  ❌ NG: {ng_n}"
        )

    # ── SKELETON ──────────────────────────────────────────────

    def cut_detected_objects(self):
        if not self.last_result or not self.last_result.masks:
            QMessageBox.warning(self, "Chưa có dữ liệu", "Detect trước khi chạy skeleton."); return
        img    = cv2.imread(self.image_paths[self.current_index])
        masks  = self.last_result.masks.data.cpu().numpy()
        orig_w = self.option_tab.orig_w.value()
        orig_h = self.option_tab.orig_h.value()
        mm_px  = self.option_tab.mm_per_pixel.value()

        for i, mask in enumerate(masks):
            rm   = resize(mask, (orig_h, orig_w), order=0, preserve_range=True).astype(bool)
            skel = skeletonize(rm)
            npx  = int(np.count_nonzero(skel))
            lmm  = npx * mm_px
            print(f"[Mask {i}]  Pixels: {npx}  |  Length: {lmm:.3f} mm")

            fig, axs = plt.subplots(1, 3, figsize=(14, 4))
            fig.patch.set_facecolor("#ffffff")
            for ax in axs: ax.set_facecolor("#f8fafc"); ax.axis("off")
            axs[0].imshow(img[..., ::-1]); axs[0].set_title("Ảnh gốc",        color="#374151")
            axs[1].imshow(rm, cmap="Blues"); axs[1].set_title("Mask vùng",     color="#374151")
            axs[2].imshow(skel, cmap="Reds"); axs[2].set_title("Skeleton",     color="#374151")
            axs[2].text(0.02, 0.98,
                f"Mask {i}\n{npx} px\n{lmm:.3f} mm",
                transform=axs[2].transAxes, fontsize=9, va="top",
                bbox=dict(facecolor="#1e40af", alpha=0.85, edgecolor="none", boxstyle="round,pad=0.4"),
                color="white")
            plt.tight_layout(); plt.show()

    # ── STATUS PILL ───────────────────────────────────────────

    def _set_status(self, text, online=True):
        c  = "#16a34a" if online else "#dc2626"
        bg = "#f0fdf4" if online else "#fef2f2"
        bd = "#86efac" if online else "#fca5a5"
        self.status_pill.setText(text)
        self.status_pill.setStyleSheet(
            f"color:{c}; font-size:11px; font-weight:600; "
            f"background-color:{bg}; border:1px solid {bd}; "
            f"border-radius:8px; padding:2px 10px; margin-right:4px;"
        )


# ══════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    pal = app.palette()
    pal.setColor(QPalette.Window,          QColor("#f5f6fa"))
    pal.setColor(QPalette.WindowText,      QColor("#1a1a2e"))
    pal.setColor(QPalette.Base,            QColor("#ffffff"))
    pal.setColor(QPalette.AlternateBase,   QColor("#f8fafc"))
    pal.setColor(QPalette.Text,            QColor("#1a1a2e"))
    pal.setColor(QPalette.Button,          QColor("#ffffff"))
    pal.setColor(QPalette.ButtonText,      QColor("#374151"))
    pal.setColor(QPalette.Highlight,       QColor("#2563eb"))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    app.setPalette(pal)

    app.setStyleSheet(LIGHT_STYLE)
    window = YOLODetector()
    window.show()
    sys.exit(app.exec_())
