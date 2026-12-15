
import re
import torch
from module_2 import root
from PyQt5.QtWidgets import (QMessageBox,QFileDialog)
import sys
from PyQt5.QtWidgets import (QFileDialog)
from PyQt5 import QtCore, QtGui, QtWidgets, sip
from PyQt5.QtGui import QStandardItemModel, QStandardItem
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QStyledItemDelegate, QStyleOptionButton, QStyle
from PyQt5.QtCore import Qt, QRect
from PyQt5.QtGui import QStandardItem
from mysql.connector import Error
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QDialog, QFrame, QGraphicsDropShadowEffect,
    QLabel, QPushButton, QVBoxLayout,
)
import cv2, numpy as np
from pathlib import Path
from typing import Final, Any, Optional, Dict
from module_2.StyleSheet import *
COLUMN_MAPPING: Dict[str, str] = {
    "Label Name":     "`Label_Name`",
    "Enable":        "`Join`",
    "OK ✔":             "`OK`",
    "NG ✘":             "`NG`",
    "Qty":       "`Quantity`",
    "Min Width":      "`Width_Min`",
    "Max Width":      "`Width_Max`",
    "Min Height":     "`Height_Min`",
    "Max Height":     "`Height_Max`",
    "Register": "`Assign_Value`",
    "Value State": "`Value_State`",
    "Value OK":  "`Value_OK`",
    "Value NG":  "`Value_NG`",
    "Confidence":     "`Confidence`",
}

# CẤU HÌNH GIÁ TRỊ MẶC ĐỊNH CHO BẢNG THÔNG SỐ MODEL
DEFAULT_ROW_VALUES: Dict[str, Any] = {
    "Enable": True,           # Mặc định có tích vào ô
    "OK ✔": False,            # Mặc định bỏ tích
    "NG ✘": False,            # Mặc định bỏ tích
    "OK 🟢": False,          # Mặc định bỏ tích
    "NG 🔴": False,          # Mặc định bỏ tích
    "Qty": "1",               # Mặc định là 1
    "Min Width": "1",         # Mặc định là 1
    "Max Width": "10000",     # Mặc định là 10000
    "Min Height": "1",        # Mặc định là 1
    "Max Height": "10000",    # Mặc định là 10000
    "Register": "",           # Không cố định auto DM, để trống cho người dùng tự do nhập các tiền tố (DM, MR, R, T, C)
    "Value State": "",        # Mặc định để trống (nếu không nhập thì không gửi)
    "Value OK": "",           # Mặc định để trống (nếu không nhập thì không gửi)
    "Value NG": "",           # Mặc định để trống (nếu không nhập thì không gửi)
    "Value": "1",             # Mặc định là 1 (tương thích ngược)
    "Confidence": "30",       # Mặc định là 30
}
import time
from module_3.yolo_factory import YoloFactory

from app_logger.app_logger import get_logger as _get_logger
from module_1.root_path import resource_path
import os
import shutil
import sys
import hashlib

_log = _get_logger('module_3.handle_option_models')

# -- CẤU HÌNH THƯ MỤC TRUNG GIAN --
if getattr(sys, 'frozen', False):
    app_data = os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA') or os.path.expanduser('~')
    BASE_DIR = os.path.join(app_data, 'MBC_Vision_Inspector')
else:
    BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

WEIGHTS_DIR = os.path.join(BASE_DIR, 'workspace_weights')
os.makedirs(WEIGHTS_DIR, exist_ok=True)

class CheckboxDelegate(QStyledItemDelegate):
    """
    Delegate tùy chỉnh vẽ duy nhất 1 ô checkbox căn giữa tuyệt đối cho các cột Enabled, OK, NG:
    - Loại bỏ hoàn toàn cờ HasCheckIndicator khi vẽ nền để tránh bị trùng lặp (double) 2 ô checkbox.
    - Vẽ 1 ô checkbox căn giữa với đầy đủ trạng thái hover, selected và tương tác nhấp chuột mượt mà.
    """
    def paint(self, painter, option, index):
        value = index.data(Qt.CheckStateRole)
        if value is None:
            super().paint(painter, option, index)
            return

        # 1. Vẽ nền (hover, selected, alternating colors) mà KHÔNG vẽ indicator mặc định ở lề trái
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QtWidgets.QStyleOptionViewItem.HasCheckIndicator
        opt.checkState = Qt.Unchecked
        opt.text = ""

        style = self.parent().style() if (self.parent() and self.parent().style()) else QtWidgets.QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter)

        # 2. Vẽ duy nhất 1 ô checkbox căn giữa tuyệt đối
        checkbox_style_option = QStyleOptionButton()
        if option.state & QStyle.State_Enabled:
            checkbox_style_option.state |= QStyle.State_Enabled
        if option.state & QStyle.State_MouseOver:
            checkbox_style_option.state |= QStyle.State_MouseOver
        if int(value) == Qt.Checked:
            checkbox_style_option.state |= QStyle.State_On
        else:
            checkbox_style_option.state |= QStyle.State_Off

        checkbox_rect = style.subElementRect(QStyle.SE_CheckBoxIndicator, checkbox_style_option, None)
        checkbox_style_option.rect = QRect(
            option.rect.x() + (option.rect.width() - checkbox_rect.width()) // 2,
            option.rect.y() + (option.rect.height() - checkbox_rect.height()) // 2,
            checkbox_rect.width(),
            checkbox_rect.height()
        )
        style.drawControl(QStyle.CE_CheckBox, checkbox_style_option, painter)

    def editorEvent(self, event, model, option, index):
        flags = index.flags()
        if not (flags & Qt.ItemIsEnabled) or not (flags & Qt.ItemIsUserCheckable):
            return False

        # Nhấp chuột trái để đổi trạng thái checkbox
        if event.type() == QtCore.QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            current_value = index.data(Qt.CheckStateRole)
            new_value = Qt.Unchecked if current_value == Qt.Checked else Qt.Checked
            model.setData(index, new_value, Qt.CheckStateRole)
            return True

        # Nhấn phím Space khi đang focus vào ô để đổi trạng thái
        if event.type() == QtCore.QEvent.KeyPress and event.key() == Qt.Key_Space:
            current_value = index.data(Qt.CheckStateRole)
            new_value = Qt.Unchecked if current_value == Qt.Checked else Qt.Checked
            model.setData(index, new_value, Qt.CheckStateRole)
            return True

        return False


class CenteredItemDelegate(QStyledItemDelegate):
    """Delegate tùy chỉnh cho các ô dữ liệu trong tableView:
    - Khi sửa trực tiếp (createEditor): ô nhập tự động cỡ 11, Segoe UI, in đậm, căn giữa.
    """
    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QtWidgets.QLineEdit):
            editor.setAlignment(Qt.AlignCenter)
            font = QtGui.QFont("Segoe UI", 11)
            font.setBold(True)
            editor.setFont(font)
        return editor


class RegisterDelegate(QStyledItemDelegate):
    """
    Delegate cho cột Register (thanh ghi PLC).
    Cho phép tự do nhập các tiền tố thanh ghi [DM, MR, R, T, C], cỡ chữ 11, font Segoe UI in đậm và căn giữa.
    """
    def createEditor(self, parent, option, index):
        editor = QtWidgets.QLineEdit(parent)
        editor.setPlaceholderText("VD: DM1009, MR100, R20, T0, C1")
        editor.setAlignment(Qt.AlignCenter)
        font = QtGui.QFont("Segoe UI", 11)
        font.setBold(True)
        editor.setFont(font)
        return editor

    def setEditorData(self, editor, index):
        val = str(index.data() or "").strip()
        editor.setText(val)
        editor.setCursorPosition(len(val))

    def setModelData(self, editor, model, index):
        raw = editor.text().strip()
        # Chuẩn hóa viết hoa cho thanh ghi, không tự động ép tiền tố DM
        formatted = raw.upper() if raw else ""
        model.setData(index, formatted, Qt.EditRole)



class CellSliderPopup(QtWidgets.QWidget):

    def __init__(self, table):
        super().__init__(table.window(), Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.table = table
        self.current_index = None
        self.current_col_name = None
        self.is_pinned = False
        self._is_updating = False

        self._init_ui()

    def _init_ui(self):
        outer_layout = QtWidgets.QVBoxLayout(self)
        outer_layout.setContentsMargins(8, 8, 8, 8)

        self.container = QtWidgets.QFrame(self)
        self.container.setObjectName("sliderPopupContainer")
        self.container.setStyleSheet(CellSliderPopup_style)

        # Đổ bóng Drop Shadow cao cấp
        shadow = QtWidgets.QGraphicsDropShadowEffect(self.container)
        shadow.setBlurRadius(16)
        shadow.setColor(QtGui.QColor(0, 0, 0, 160))
        shadow.setOffset(0, 4)
        self.container.setGraphicsEffect(shadow)

        inner_layout = QtWidgets.QVBoxLayout(self.container)
        inner_layout.setContentsMargins(10, 8, 10, 8)
        inner_layout.setSpacing(6)

        # 1. Tiêu đề + Giá trị + Nút đóng
        top_row = QtWidgets.QHBoxLayout()
        self.lbl_title = QtWidgets.QLabel("Thông số")
        self.lbl_title.setStyleSheet("font-weight: bold; color: #38BDF8; font-size: 10pt;")

        self.lbl_value = QtWidgets.QLabel("0")
        self.lbl_value.setStyleSheet(lbl_value_style)

        self.btn_close = QtWidgets.QPushButton("✕")
        self.btn_close.setObjectName("closeBtn")
        self.btn_close.setFixedSize(18, 18)
        self.btn_close.setToolTip("Đóng thanh trượt (Esc)")
        self.btn_close.clicked.connect(self.hide)

        top_row.addWidget(self.lbl_title)
        top_row.addStretch()
        top_row.addWidget(self.lbl_value)
        top_row.addSpacing(6)
        top_row.addWidget(self.btn_close)
        inner_layout.addLayout(top_row)

        # 2. Thanh trượt Slider và nút [-] / [+]
        mid_row = QtWidgets.QHBoxLayout()
        self.btn_minus = QtWidgets.QPushButton("-")
        self.btn_minus.setFixedSize(22, 22)
        self.btn_minus.setToolTip("Giảm giá trị")
        self.btn_minus.clicked.connect(self._step_down)

        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.setFixedWidth(175)
        self.slider.valueChanged.connect(self._on_slider_value_changed)

        self.btn_plus = QtWidgets.QPushButton("+")
        self.btn_plus.setFixedSize(22, 22)
        self.btn_plus.setToolTip("Tăng giá trị")
        self.btn_plus.clicked.connect(self._step_up)

        mid_row.addWidget(self.btn_minus)
        mid_row.addWidget(self.slider)
        mid_row.addWidget(self.btn_plus)
        inner_layout.addLayout(mid_row)

        # 3. Phím bấm chọn nhanh (presets)
        self.preset_widget = QtWidgets.QWidget()
        self.preset_layout = QtWidgets.QHBoxLayout(self.preset_widget)
        self.preset_layout.setContentsMargins(0, 0, 0, 0)
        self.preset_layout.setSpacing(4)
        inner_layout.addWidget(self.preset_widget)

        outer_layout.addWidget(self.container)

    def _is_table_valid(self):
        try:
            return self.table is not None and not sip.isdeleted(self.table)
        except (RuntimeError, AttributeError):
            return False

    def attach_to_cell(self, index, col_name, pinned=False):
        if not self._is_table_valid():
            self.hide()
            return
        if not index.isValid() or col_name not in SLIDER_COLUMN_CONFIGS:
            self.hide()
            return
        try:
            if not self.table.isEnabled():
                self.hide()
                return
        except (RuntimeError, AttributeError):
            self.hide()
            return

        cfg = SLIDER_COLUMN_CONFIGS[col_name]
        self.current_index = QtCore.QPersistentModelIndex(index)
        self.current_col_name = col_name
        self.is_pinned = pinned
        self.lbl_title.setText(cfg.get("title", col_name))

        # Đọc và phân tích giá trị hiện tại từ ô
        raw_val = str(index.data() or "").strip()
        num_val = cfg["min"]
        if col_name == "Register":
            # Tự động tách tiền tố động (DM, MR, R, T, C...) và số địa chỉ
            match = re.match(r'^([A-Za-z]+)?\s*(\d*)$', raw_val.strip().upper())
            prefix = match.group(1) if match and match.group(1) else ""
            clean_str = match.group(2) if match and match.group(2) else ""
            if clean_str.isdigit():
                num_val = int(clean_str)
            self._current_register_prefix = prefix
        else:
            digits = "".join([c for c in raw_val if c.isdigit()])
            if digits:
                num_val = int(digits)

        slider_max = max(cfg["max"], num_val)
        slider_min = min(cfg["min"], num_val)
        self.slider.setRange(slider_min, slider_max)
        self.slider.setSingleStep(cfg.get("step", 1))

        self._is_updating = True
        self.slider.setValue(num_val)
        self._update_display(num_val, cfg)
        self._is_updating = False

        # Cập nhật các nút chọn nhanh (presets)
        while self.preset_layout.count():
            child = self.preset_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        presets = cfg.get("presets", [])
        if col_name == "Register":
            pfx = getattr(self, '_current_register_prefix', '') or "DM"
        else:
            pfx = cfg.get("prefix", "")
        unit = cfg.get("unit", "")
        for p in presets:
            btn = QtWidgets.QPushButton(f"{pfx}{p}{unit}")
            btn.setProperty("class", "chipBtn")
            btn.setFixedHeight(18)
            btn.clicked.connect(lambda checked=False, val=p: self.slider.setValue(val))
            self.preset_layout.addWidget(btn)

        self.adjustSize()
        self._reposition()
        self.show()

    def _update_display(self, val, cfg):
        if self.current_col_name == "Register":
            prefix = getattr(self, '_current_register_prefix', '')
        else:
            prefix = cfg.get("prefix", "")
        unit = cfg.get("unit", "")
        self.lbl_value.setText(f"{prefix}{val}{unit}")

    def _step_down(self):
        cfg = SLIDER_COLUMN_CONFIGS.get(self.current_col_name, {})
        step = cfg.get("step", 1)
        self.slider.setValue(self.slider.value() - step)

    def _step_up(self):
        cfg = SLIDER_COLUMN_CONFIGS.get(self.current_col_name, {})
        step = cfg.get("step", 1)
        self.slider.setValue(self.slider.value() + step)

    def _on_slider_value_changed(self, val):
        if self._is_updating or not self.current_index or not self.current_index.isValid():
            return
        if not self._is_table_valid():
            return
        try:
            cfg = SLIDER_COLUMN_CONFIGS.get(self.current_col_name, {})
            self._update_display(val, cfg)

            if self.current_col_name == "Register":
                prefix = getattr(self, '_current_register_prefix', '')
            else:
                prefix = cfg.get("prefix", "")
            formatted = f"{prefix}{val}"
            model = self.table.model()
            if model and not sip.isdeleted(model):
                idx = QtCore.QModelIndex(self.current_index)
                model.setData(idx, formatted, Qt.EditRole)
        except (RuntimeError, AttributeError):
            pass

    def _reposition(self):
        if not self._is_table_valid():
            return
        if not self.current_index or not self.current_index.isValid():
            return
        try:
            rect = self.table.visualRect(QtCore.QModelIndex(self.current_index))
            if not rect.isValid():
                return

            viewport = self.table.viewport()
            if not self._is_table_valid() or sip.isdeleted(viewport):
                return

            global_bottom_left = viewport.mapToGlobal(rect.bottomLeft())
            pop_w = self.width() if self.width() > 10 else 240
            pop_h = self.height() if self.height() > 10 else 85

            x = global_bottom_left.x() + (rect.width() - pop_w) // 2
            y = global_bottom_left.y() + 2

            desktop = QtWidgets.QApplication.desktop()
            screen_geo = desktop.availableGeometry(global_bottom_left)
            if y + pop_h > screen_geo.bottom():
                global_top_left = viewport.mapToGlobal(rect.topLeft())
                y = global_top_left.y() - pop_h - 2

            if x < screen_geo.left():
                x = screen_geo.left() + 10
            elif x + pop_w > screen_geo.right():
                x = screen_geo.right() - pop_w - 10

            self.move(x, y)
        except (RuntimeError, AttributeError):
            pass

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):
        if not self.is_pinned:
            cursor_pos = QtGui.QCursor.pos()
            if not self.geometry().contains(cursor_pos):
                self.hide()
        super().leaveEvent(event)


class TableSliderController(QtCore.QObject):
    """
    Bộ điều khiển kết nối giữa tableView và CellSliderPopup:
    - Lắng nghe sự kiện click hoặc trỏ chuột (hover) trên ô để hiển thị thanh trượt.
    - Ẩn thanh trượt khi cuộn trang, đổi tab, click ra ngoài hoặc click đúp vào ô để gõ phím.
    """
    def __init__(self, table, model_column, processor=None):
        super().__init__(table)
        self.table = table
        self.model_column = model_column
        self.processor = processor
        self.popup = CellSliderPopup(table)

        self.hover_timer = QtCore.QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(280)
        self.hover_timer.timeout.connect(self._on_hover_timeout)
        self.pending_hover_index = None

        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)

        self.table.clicked.connect(self._on_cell_clicked)
        self.table.doubleClicked.connect(self._on_cell_double_clicked)
        if self.table.selectionModel():
            self.table.selectionModel().currentChanged.connect(self._on_current_changed)

        self.table.viewport().installEventFilter(self)

        self.table.verticalScrollBar().valueChanged.connect(self.popup.hide)
        self.table.horizontalScrollBar().valueChanged.connect(self.popup.hide)

    def _is_valid(self, qobj):
        try:
            return qobj is not None and not sip.isdeleted(qobj)
        except (RuntimeError, AttributeError):
            return False

    def _get_col_name(self, col):
        if 0 <= col < len(self.model_column):
            return self.model_column[col]
        return None

    def _on_cell_clicked(self, index):
        try:
            if not self._is_valid(self.table) or not self._is_valid(self.popup):
                return
            if not self.table.isEnabled():
                self.popup.hide()
                return
            col_name = self._get_col_name(index.column())
            if col_name in SLIDER_COLUMN_CONFIGS:
                self.popup.attach_to_cell(index, col_name, pinned=True)
            else:
                self.popup.hide()
        except (RuntimeError, AttributeError):
            pass

    def _on_cell_double_clicked(self, index):
        try:
            if self._is_valid(self.popup):
                self.popup.hide()
            if index.isValid() and index.column() == 0:
                if self.processor and hasattr(self.processor, 'open_edit_line_dialog'):
                    self.processor.open_edit_line_dialog(index.row())
        except (RuntimeError, AttributeError):
            pass

    def _on_current_changed(self, current, previous):
        try:
            if not self._is_valid(self.table) or not self._is_valid(self.popup):
                return
            if not self.table.isEnabled() or not current.isValid():
                self.popup.hide()
                return
            col_name = self._get_col_name(current.column())
            if col_name in SLIDER_COLUMN_CONFIGS:
                self.popup.attach_to_cell(current, col_name, pinned=True)
            else:
                self.popup.hide()
        except (RuntimeError, AttributeError):
            pass

    def _on_hover_timeout(self):
        try:
            if not self._is_valid(self.table) or not self._is_valid(self.popup):
                return
            if not self.table.isEnabled():
                return
            if self.pending_hover_index and self.pending_hover_index.isValid():
                col_name = self._get_col_name(self.pending_hover_index.column())
                if col_name in SLIDER_COLUMN_CONFIGS:
                    self.popup.attach_to_cell(QtCore.QModelIndex(self.pending_hover_index), col_name, pinned=False)
        except (RuntimeError, AttributeError):
            pass

    def eventFilter(self, obj, event):
        try:
            if not self._is_valid(self.table):
                return False
            viewport = self.table.viewport()
            if not self._is_valid(viewport):
                return False
        except (RuntimeError, AttributeError):
            return False

        try:
            if obj == viewport:
                if event.type() == QtCore.QEvent.MouseMove:
                    if not self.table.isEnabled():
                        return super().eventFilter(obj, event)
                    pos = event.pos()
                    index = self.table.indexAt(pos)
                    if index.isValid():
                        col_name = self._get_col_name(index.column())
                        if col_name in SLIDER_COLUMN_CONFIGS:
                            if self._is_valid(self.popup) and self.popup.isVisible() and self.popup.current_index == index:
                                pass
                            elif self._is_valid(self.popup) and self.popup.isVisible() and self.popup.is_pinned:
                                pass
                            else:
                                self.pending_hover_index = QtCore.QPersistentModelIndex(index)
                                self.hover_timer.start()
                        else:
                            self.hover_timer.stop()
                            if self._is_valid(self.popup) and self.popup.isVisible() and not self.popup.is_pinned:
                                cursor_pos = QtGui.QCursor.pos()
                                if not self.popup.geometry().contains(cursor_pos):
                                    self.popup.hide()
                    else:
                        self.hover_timer.stop()
                elif event.type() in (QtCore.QEvent.Leave, QtCore.QEvent.Wheel):
                    self.hover_timer.stop()
                    if self._is_valid(self.popup) and self.popup.isVisible() and not self.popup.is_pinned:
                        cursor_pos = QtGui.QCursor.pos()
                        if not self.popup.geometry().contains(cursor_pos):
                            self.popup.hide()
        except (RuntimeError, AttributeError):
            return False

        try:
            return super().eventFilter(obj, event)
        except (RuntimeError, AttributeError):
            return False


class Process_Model:
    dict_active_tasks = {}
    main_core = None

    def __init__(self,uic):
        self.model = None
        self.file_path = None
        self.uic = uic
        self.main_core = None
        self.list_layer = []
        self.list_layer_save = []
        self.keys_mapping = list(COLUMN_MAPPING.keys())
        self.file_path_detect = None
        self.model_loader = None
        self.path_object = None
        self.parametes_model = None
        self.result_model = None
        self.process_image_func = None
        self.is_unlocked = False
        self.camera_id = None
        self.camera_name = ""
        self.item_code = ""
        self.model_number = None
        self.model_id = None
        self.cursor = None
        self.connect_db = None
        self.active_tasks = {}
        self.uic.processor = self
        self.uic.ui_child = None 
        self.uic.i_code = None
        self.uic.db = None
        self.uic.connect_db = None
        self.uic.cursor = None
        self.uic.model_column = list(COLUMN_MAPPING.keys())
        self.uic.model = QStandardItemModel(0, len(self.uic.model_column))
        self.uic.model.setHorizontalHeaderLabels(self.uic.model_column)
        if hasattr(self.uic, 'tableView'):
            self.uic.tableView.setModel(self.uic.model)
            self.uic.tableView.setContextMenuPolicy(Qt.CustomContextMenu)
            self.uic.tableView.customContextMenuRequested.connect(self.show_table_context_menu)
            self._setup_table_delegates()
            self.format_all_table_items()
            self._setup_column_widths()
            self.slider_controller = TableSliderController(self.uic.tableView, self.uic.model_column, processor=self)

        self.uic.model.itemChanged.connect(self._on_table_item_changed)
        self.uic.is_unlocked = False
        if hasattr(self.uic, 'horizontalLayout') and hasattr(self.uic, 'groupBox_4'):
            if not hasattr(self.uic, 'pushButton_config_history'):
                self.uic.pushButton_config_history = QtWidgets.QPushButton(self.uic.groupBox_4)
                self.uic.pushButton_config_history.setMinimumSize(QtCore.QSize(0, 40))
                self.uic.pushButton_config_history.setMaximumSize(QtCore.QSize(40, 16777215))
                self.uic.pushButton_config_history.setStyleSheet(Process_Model_pushButton_config_history)
                self.uic.pushButton_config_history.setText("")
                icon_hist = QtGui.QIcon()
                icon_hist.addPixmap(QtGui.QPixmap(resource_path("module_3/assert/icon/history.png")), QtGui.QIcon.Normal, QtGui.QIcon.Off)
                self.uic.pushButton_config_history.setIcon(icon_hist)
                self.uic.pushButton_config_history.setIconSize(QtCore.QSize(25, 25))
                self.uic.pushButton_config_history.setObjectName("pushButton_config_history")
                self.uic.pushButton_config_history.setToolTip("🕒 Xem Lịch Sử Cấu Hình, So Sánh Diff & Rollback")
                self.uic.horizontalLayout.addWidget(self.uic.pushButton_config_history)

        if hasattr(self.uic, 'comboBox_imgsz'):
            self.uic.comboBox_imgsz.currentTextChanged.connect(self._on_imgsz_changed_warmup)

        self.set_ui_enabled(False)

    def _on_imgsz_changed_warmup(self, text):
        """Tự động chạy detect ảnh đen làm nóng lại model nếu người dùng đổi imgsz trên UI."""
        if self.result_model is not None and hasattr(self.result_model, 'warmup'):
            try:
                sz = int(str(text).strip())
                conf_val = int(self.uic.spinBox_confidenc_score.value()) / 100.0 if hasattr(self.uic, 'spinBox_confidenc_score') else 0.25
                self.result_model.warmup(imgsz=sz, conf=conf_val)
            except Exception as e:
                _log.debug("_on_imgsz_changed_warmup: %s", e)

    def _setup_table_view_style(self):
        if not hasattr(self.uic, 'tableView') or self.uic.tableView is None:
            return
        table = self.uic.tableView

        table.setStyleSheet(setup_table)

        table.verticalHeader().setDefaultSectionSize(36)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.horizontalHeader().setHighlightSections(False)
        table.horizontalHeader().setStretchLastSection(True)

        self._format_table_headers()
        self._setup_column_widths()

    def _setup_column_widths(self):

        if not hasattr(self.uic, 'tableView') or self.uic.tableView is None:
            return
        table = self.uic.tableView
        header = table.horizontalHeader()
        if not header:
            return

        header.setCascadingSectionResizes(False)
        header.setStretchLastSection(False)
        header.setHighlightSections(False)

        ROW_HEIGHT = 42
        v_header = table.verticalHeader()
        if v_header:
            v_header.setDefaultSectionSize(ROW_HEIGHT)
            v_header.setMinimumSectionSize(28)

        if hasattr(self.uic, 'model') and self.uic.model is not None:
            for r in range(self.uic.model.rowCount()):
                table.setRowHeight(r, ROW_HEIGHT)

        font_header = QtGui.QFont("Segoe UI", 11)
        font_header.setBold(True)
        fm_header = QtGui.QFontMetrics(font_header)

        font_cell = QtGui.QFont("Segoe UI", 11)
        font_cell.setBold(True)
        fm_cell = QtGui.QFontMetrics(font_cell)
        model_cols = getattr(self.uic, 'model_column', [])
        for i, col_name in enumerate(model_cols):
            header.setSectionResizeMode(i, QtWidgets.QHeaderView.Interactive)

            if col_name == "Label Name":

                max_label_w = max(
                    fm_header.horizontalAdvance("Label Name"),
                    fm_header.horizontalAdvance("Label Name".upper())
                ) + 40  

                if hasattr(self.uic, 'model') and self.uic.model is not None:
                    for r in range(self.uic.model.rowCount()):
                        item = self.uic.model.item(r, i)
                        if item and item.text():
                            w = fm_cell.horizontalAdvance(item.text()) + 32 
                            if w > max_label_w:
                                max_label_w = w

                table.setColumnWidth(i, max(130, max_label_w))
            else:
                text_w = max(
                    fm_header.horizontalAdvance(col_name),
                    fm_header.horizontalAdvance(col_name.upper())
                )
                col_w = text_w + 32 
                table.setColumnWidth(i, col_w)

    def _setup_table_delegates(self):

        if not hasattr(self.uic, 'tableView') or self.uic.tableView is None:
            return
        
        centered_delegate = CenteredItemDelegate(self.uic.tableView)
        self.uic.tableView.setItemDelegate(centered_delegate)

        checkbox_delegate = CheckboxDelegate(self.uic.tableView)
        for chk_col in [self.keys_mapping[1], self.keys_mapping[2], self.keys_mapping[3]]:
            if chk_col in self.uic.model_column:
                self.uic.tableView.setItemDelegateForColumn(self.uic.model_column.index(chk_col), checkbox_delegate)

        if "Register" in self.uic.model_column:
            self.uic.tableView.setItemDelegateForColumn(
                self.uic.model_column.index("Register"),
                RegisterDelegate(self.uic.tableView)
            )

    def _format_table_headers(self):
        if not hasattr(self.uic, 'model') or self.uic.model is None:
            return
        font_header = QtGui.QFont("Segoe UI", 11)
        font_header.setBold(True)
        for col in range(self.uic.model.columnCount()):
            h_item = self.uic.model.horizontalHeaderItem(col)
            if h_item:
                h_item.setFont(font_header)
                h_item.setTextAlignment(Qt.AlignCenter)
                h_item.setForeground(QtGui.QBrush(QtGui.QColor("#1F4E78")))

    def format_all_table_items(self):
        if hasattr(self.uic, '_cached_model_config'):
            self.uic._cached_model_config = None
        if not hasattr(self.uic, 'model') or self.uic.model is None:
            return
        model = self.uic.model
        font_cell = QtGui.QFont("Segoe UI", 11)
        font_cell.setBold(True)

        model.blockSignals(True)
        try:
         
            for col in range(model.columnCount()):
                h_item = model.horizontalHeaderItem(col)
                if h_item:
                    h_item.setFont(font_cell)
                    h_item.setTextAlignment(Qt.AlignCenter)
                    h_item.setForeground(QtGui.QBrush(QtGui.QColor("#1F4E78")))

    
            for row in range(model.rowCount()):
                v_item = model.verticalHeaderItem(row)
                if v_item:
                    v_item.setFont(font_cell)
                    v_item.setTextAlignment(Qt.AlignCenter)
                    v_item.setForeground(QtGui.QBrush(QtGui.QColor("#1F4E78")))

                for col in range(model.columnCount()):
                    item = model.item(row, col)
                    if item:
                        item.setFont(font_cell)
                        item.setTextAlignment(Qt.AlignCenter)
        finally:
            model.blockSignals(False)

    def create_table_row_items(self, label_name: str, custom_values: Optional[dict] = None) -> list:
        values_dict = custom_values or {}
        row_items = []
        font_cell = QtGui.QFont("Segoe UI", 11)
        font_cell.setBold(True)

        for col_name in self.uic.model_column:
            item = QStandardItem()
            item.setFont(font_cell)
            item.setTextAlignment(Qt.AlignCenter)

            if col_name == self.keys_mapping[0]:  # "Label Name"
                item.setText(str(label_name))
            elif col_name in [self.keys_mapping[1], self.keys_mapping[2], self.keys_mapping[3]]:
                item.setCheckable(True)
                if col_name in values_dict and values_dict[col_name] is not None:
                    is_chk = bool(values_dict[col_name])
                else:
                    is_chk = bool(DEFAULT_ROW_VALUES.get(col_name, False))
                item.setCheckState(Qt.Checked if is_chk else Qt.Unchecked)
            else:
                val = values_dict.get(col_name)
                if col_name in ("Value State", "Value OK", "Value NG"):
                    if val is None or str(val).strip() == "" or str(val).strip().lower() in ('none', 'no value', 'null'):
                        val_str = ""
                    else:
                        val_str = str(val).strip()
                elif col_name == "Register":
                    val_str = str(val).strip().upper() if val is not None else ""
                elif val is None or str(val).strip() == "" or (str(val).strip() == "0" and col_name in (
                    "Max Width", "Max Height", "Qty", "Confidence", "Min Width", "Min Height"
                )):
                    val_str = str(DEFAULT_ROW_VALUES.get(col_name, "0"))
                else:
                    val_str = str(val).strip()

                item.setText(val_str)
            row_items.append(item)
        return row_items

    def _on_table_item_changed(self, item):
        """Đảm bảo cột Register luôn có tiền tố 'DM', và toàn bộ ô nhập vào đều có font 11 Bold và căn giữa."""
        if hasattr(self.uic, '_cached_model_config'):
            self.uic._cached_model_config = None
        if not hasattr(self.uic, 'model_column') or item is None:
            return
        
        self.uic.model.blockSignals(True)
        try:
            font = QtGui.QFont("Segoe UI", 11)
            font.setBold(True)
            item.setFont(font)
            item.setTextAlignment(Qt.AlignCenter)

            if "Register" in self.uic.model_column:
                reg_idx = self.uic.model_column.index("Register")
                if item.column() == reg_idx:
                    txt = item.text().strip()
                    # Không tự động ép tiền tố DM, chỉ tự động viết hoa (UPPER) cho chuẩn định dạng
                    if txt and txt != txt.upper():
                        item.setText(txt.upper())
        finally:
            self.uic.model.blockSignals(False)

    def get_current_camera_id(self):
        """Lấy camera_id từ thuộc tính hoặc từ comboBox_camera_id."""
        if getattr(self, 'camera_id', None) is not None:
            return self.camera_id
        if hasattr(self, 'uic') and hasattr(self.uic, 'comboBox_camera_id'):
            txt = self.uic.comboBox_camera_id.currentText().strip()
            if txt.isdigit():
                self.camera_id = int(txt)
                return self.camera_id
        if self.cursor and getattr(self, 'camera_name', None):
            try:
                self.cursor.execute("SELECT id FROM NUMS_CAMERA WHERE nums_camera = %s LIMIT 1", (self.camera_name,))
                r = self.cursor.fetchone()
                if r:
                    self.camera_id = r[0]
                    return self.camera_id
            except Exception:
                pass
        return getattr(self, 'camera_id', None)

    def get_current_model_id(self):
        """Lấy model_id từ model_number, comboBox_model_id hoặc model_id của tab hiện tại."""
        if getattr(self, 'model_number', None) is not None:
            try:
                mod_str = str(self.model_number).removeprefix('model-').strip()
                if mod_str.isdigit():
                    self.model_id = int(mod_str)
                    return self.model_id
            except (ValueError, TypeError):
                pass
        if hasattr(self, 'uic') and hasattr(self.uic, 'comboBox_model_id'):
            txt = getattr(self.uic.comboBox_model_id, 'currentText', lambda: "")()
            if isinstance(txt, str) and txt.strip().isdigit():
                self.model_id = int(txt.strip())
                return self.model_id
        if getattr(self, 'model_id', None) is not None:
            return self.model_id
        return 1

    def show_table_context_menu(self, pos):
        """Hiển thị menu ngữ cảnh chuột phải khi chọn các dòng trên tableView."""
        if hasattr(self, 'slider_controller') and self.slider_controller:
            self.slider_controller.popup.hide()

        # Đảm bảo nếu nhấp chuột vào 1 dòng chưa được chọn thì tự động chọn dòng đó
        index_at_pos = self.uic.tableView.indexAt(pos)
        if index_at_pos.isValid():
            selected_rows = [idx.row() for idx in self.uic.tableView.selectionModel().selectedRows()]
            if index_at_pos.row() not in selected_rows:
                self.uic.tableView.selectRow(index_at_pos.row())

        selected_indexes = self.uic.tableView.selectionModel().selectedRows()
        if not selected_indexes:
            return

        selected_labels = []
        for idx in selected_indexes:
            row = idx.row()
            item = self.uic.model.item(row, 0)
            if item:
                lbl_name = item.text().strip()
                if lbl_name and lbl_name not in selected_labels:
                    selected_labels.append(lbl_name)

        if not selected_labels:
            return

        menu = QtWidgets.QMenu(self.uic.tableView)
        menu.setStyleSheet(show_table_context_menu_style)

        target_row = selected_indexes[0].row()
        label_target = selected_labels[0]
        action_edit_line = menu.addAction(f"✏️ Edit Line ({label_target})" if len(selected_labels) == 1 else "✏️ Edit Line (Chỉnh sửa dòng đầu tiên)...")
        action_add_task = menu.addAction(f"➕ Thêm {len(selected_labels)} nhãn đã chọn vào Task Calculator...")

        try:
            action = menu.exec_(self.uic.tableView.viewport().mapToGlobal(pos))
        finally:
            menu.hide()
            menu.setParent(None)
            menu.deleteLater()

        if action == action_edit_line:
            self.open_edit_line_dialog(target_row)
        elif action == action_add_task:
            self.add_selected_labels_to_task(selected_labels)

    def _get_top_level_window(self):
        """Trả về cửa sổ top-level thực sự (Core Parameter Module) thay vì centralwidget nhúng trong Tab."""
        if hasattr(self.uic, 'tableView') and self.uic.tableView is not None:
            win = self.uic.tableView.window()
            if win is not None:
                return win
        if hasattr(self.uic, 'centralwidget') and self.uic.centralwidget is not None:
            win = self.uic.centralwidget.window()
            if win is not None:
                return win
        return None

    def open_edit_line_dialog(self, row: int):
        """Mở UI EditLineDialog để hiển thị và chỉnh sửa toàn bộ thông số của dòng được chọn."""
        if getattr(self, '_is_edit_line_open', False):
            return
        if not hasattr(self.uic, 'model') or self.uic.model is None:
            return
        if row < 0 or row >= self.uic.model.rowCount():
            return

        model = self.uic.model
        model_column = getattr(self.uic, 'model_column', list(COLUMN_MAPPING.keys()))

        row_data = {}
        for col, col_name in enumerate(model_column):
            item = model.item(row, col)
            if item is not None:
                if item.isCheckable():
                    row_data[col_name] = (item.checkState() == Qt.Checked)
                else:
                    row_data[col_name] = item.text().strip()
            else:
                row_data[col_name] = DEFAULT_ROW_VALUES.get(col_name, "")

        cam_text = self.uic.comboBox_camera_id.currentText() if hasattr(self.uic, 'comboBox_camera_id') else ""
        model_text = self.uic.comboBox_model_id.currentText() if hasattr(self.uic, 'comboBox_model_id') else ""
        is_editable = True
        if hasattr(self.uic, 'tableView') and not self.uic.tableView.isEnabled():
            is_editable = False

        self._is_edit_line_open = True
        dlg = None
        try:
            from module_3.edit_line_dialog import EditLineDialog
            dlg = EditLineDialog(
                row_data=row_data,
                model_column=model_column,
                camera_name=str(cam_text),
                model_name=str(model_text),
                row_index=row,
                is_editable=is_editable,
                parent=self._get_top_level_window()
            )
            if dlg.exec_() == QtWidgets.QDialog.Accepted:
                updated_data = dlg.get_updated_values()
                self._apply_row_updates(row, updated_data)
        finally:
            if dlg is not None:
                try:
                    dlg.hide()
                    dlg.close()
                    dlg.setParent(None)
                    dlg.deleteLater()
                    QtWidgets.QApplication.processEvents()
                except Exception:
                    pass
            self._is_edit_line_open = False

    def _apply_row_updates(self, row: int, updated_data: dict):
        """Cập nhật các giá trị đã chỉnh sửa từ EditLineDialog vào model tableView."""
        if not hasattr(self.uic, 'model') or self.uic.model is None:
            return
        if row < 0 or row >= self.uic.model.rowCount():
            return

        model = self.uic.model
        model_column = getattr(self.uic, 'model_column', list(COLUMN_MAPPING.keys()))

        model.blockSignals(True)
        try:
            font_cell = QtGui.QFont("Segoe UI", 11)
            font_cell.setBold(True)

            for col, col_name in enumerate(model_column):
                if col_name in updated_data:
                    val = updated_data[col_name]
                    item = model.item(row, col)
                    if item is None:
                        item = QStandardItem()
                        model.setItem(row, col, item)

                    item.setFont(font_cell)
                    item.setTextAlignment(Qt.AlignCenter)

                    if col_name in [self.keys_mapping[1], self.keys_mapping[2], self.keys_mapping[3]]:
                        item.setCheckable(True)
                        is_checked = bool(val)
                        item.setCheckState(Qt.Checked if is_checked else Qt.Unchecked)
                    else:
                        val_str = str(val).strip() if val is not None else ""
                        if col_name == "Register":
                            val_str = val_str.upper()
                        item.setText(val_str)
        finally:
            model.blockSignals(False)

        if hasattr(self.uic, '_cached_model_config'):
            self.uic._cached_model_config = None

        self.format_all_table_items()
        self._setup_column_widths()
        _log.info(
            "Cập nhật thành công thông số dòng %d (Nhãn '%s') qua Edit Line UI",
            row + 1, updated_data.get("Label Name", "")
        )

    def add_selected_labels_to_task(self, selected_labels: list):
        """Mở popup chọn Task đích để nạp các nhãn đã chọn."""
        cam_id = self.get_current_camera_id()
        mod_id = self.get_current_model_id()
        if not cam_id:
            QMessageBox.warning(None, "Chưa chọn Camera", "Không tìm thấy thông tin Camera ID. Vui lòng kiểm tra lại cấu hình Camera!")
            return

        from module_3.select_task_dialog import SelectTaskForLabelsDialog
        dlg = SelectTaskForLabelsDialog(
            camera_id=cam_id,
            model_id=mod_id,
            selected_labels=selected_labels,
            cursor=self.cursor,
            connection=self.connect_db,
            parent=None
        )
        dlg.exec_()
        self.load_task_calculator_config()

    def open_task_workspace(self):
        """Mở Task Workspace Dialog quản lý các task tính toán của tab model hiện tại."""
        cam_id = self.get_current_camera_id()
        mod_id = self.get_current_model_id()
        if not cam_id:
            QMessageBox.warning(None, "Chưa chọn Camera", "Không tìm thấy thông tin Camera ID. Vui lòng kiểm tra lại cấu hình Camera!")
            return

        cur_task_type = (
            self.uic.comboBox_source_task.currentText()
            if hasattr(self.uic, 'comboBox_source_task') and self.uic.comboBox_source_task is not None
            else YoloFactory.TASK_BBOX
        )
        from module_3.task_workspace_dialog import TaskWorkspaceDialog
        dlg = TaskWorkspaceDialog(
            camera_id=cam_id,
            camera_name=self.camera_name,
            model_id=mod_id,
            model_task_type=cur_task_type,
            item_code=self.item_code,
            cursor=self.cursor,
            connection=self.connect_db,
            parent=None
        )
        dlg.exec_()
        self.load_task_calculator_config()

    def dialog_task_will_be_update_soon(self):
        """Tạo 1 hộp thoại thông báo cho user biết task này sẽ được update trong thời gian sớm."""
        parent_win = self._get_top_level_window() if hasattr(self, '_get_top_level_window') else None
        dialog = QDialog(parent_win)
        dialog.setAttribute(Qt.WA_DeleteOnClose, True)
        dialog.setModal(True)
        dialog.setFixedWidth(420)
        dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setAttribute(Qt.WA_TranslucentBackground)

        # Layout ngoài chừa khoảng trống để hiển thị đổ bóng
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(24, 24, 24, 24)

        card = QFrame()
        card.setObjectName("card")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(32)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 70))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 32, 32, 28)
        layout.setSpacing(12)

        icon = QLabel("🚀")
        icon.setObjectName("icon")
        icon.setFixedSize(72, 72)
        icon.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon, alignment=Qt.AlignHCenter)

        title = QLabel("Sắp ra mắt")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        message = QLabel(
            "Tính năng này đang được hoàn thiện và sẽ được cập nhật trong thời gian sớm.\n"
            "Cảm ơn bạn!"
        )
        message.setObjectName("message")
        message.setAlignment(Qt.AlignCenter)
        message.setWordWrap(True)
        layout.addWidget(message)

        layout.addSpacing(12)

        btn = QPushButton("Đã hiểu")
        btn.setObjectName("okBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(42)
        btn.setDefault(True)
        btn.clicked.connect(dialog.accept)
        layout.addWidget(btn)

        dialog.setStyleSheet(task_will_be_soon)

        try:
            dialog.exec_()
        finally:
            try:
                dialog.hide()
                dialog.setParent(None)
                dialog.deleteLater()
            except Exception:
                pass
        
    def get_key_model(self):
        """Trả về tuple key_model dạng ('camera-X', 'model-Y')."""
        cam_str = str(self.camera_name) if getattr(self, 'camera_name', None) else ""
        if not cam_str and getattr(self, 'camera_id', None):
            cam_str = str(self.camera_id)
        if not cam_str:
            cam_str = "1"
        cam_num = cam_str.removeprefix("camera-").removeprefix("built-in-")
        cam_key = f"camera-{cam_num}"

        mod_num = self.get_current_model_id()
        mod_key = f"model-{str(mod_num).removeprefix('model-')}"

        return (cam_key, mod_key)

    def load_task_calculator_config(self):
        """Tải cấu hình các task còn hiệu lực của camera và tab model này vào bộ nhớ để inference sử dụng."""
        cam_id = self.get_current_camera_id()
        mod_id = self.get_current_model_id()
        if not self.cursor or not cam_id:
            return
        try:
            from module_3.task_calculator_db import (
                ensure_task_calculator_tables,
                get_tasks_by_camera,
                get_task_rules,
                get_multishot_rule,
                get_roi_rule
            )
            ensure_task_calculator_tables(self.cursor, self.connect_db)
            all_tasks = get_tasks_by_camera(self.cursor, cam_id, mod_id)
            
            key_model = self.get_key_model()
            tasks_list = []
            for t in all_tasks:
                if t.get('task_type') == 'MULTI_SHOT_AGGREGATION':
                    t['multishot_rule'] = t.get('multishot_rule') or get_multishot_rule(self.cursor, t['id'])
                elif t.get('task_type') == 'ROI_ZONE_INSPECTION':
                    t['roi_rule'] = t.get('roi_rule') or get_roi_rule(self.cursor, t['id'])
                elif t.get('task_type') == 'OBB_INSPECTION':
                    from module_3.obb_task_db import get_obb_rule
                    t['obb_rule'] = t.get('obb_rule') or get_obb_rule(self.cursor, t['id'])
                elif t.get('task_type') == 'SEG_INSPECTION':
                    from module_3.seg_task_db import get_seg_rule
                    t['seg_rule'] = t.get('seg_rule') or get_seg_rule(self.cursor, t['id'])
                else:
                    t['rules'] = t.get('rules') or get_task_rules(self.cursor, t['id'])
                tasks_list.append(t)
            
            if not isinstance(self.active_tasks, dict):
                self.active_tasks = {}
            self.active_tasks[key_model] = tasks_list
            Process_Model.dict_active_tasks[key_model] = tasks_list
            active_count = sum(1 for t in tasks_list if t.get('enabled'))
            _log.info("Loaded %d geometric tasks (active: %d, disabled: %d) for key_model=%s (camera_id=%s, model_id=%s)", 
                      len(tasks_list), active_count, len(tasks_list) - active_count, key_model, cam_id, mod_id)
        except Exception as e:
            _log.error("Error loading task calculator config: %s", e)

    def toggle_lock(self, cursor, connect_db):
        if getattr(self, 'is_unlocked', False):
            self.lock_gui(cursor, connect_db, method=False, boolen=False)
            self.is_unlocked = False
            self.current_role = None
            self.current_user = None
            self.uic.pushButton_edit_params.setText("Edit Parameters")
        else:
            self.lock_gui(cursor, connect_db, method=True, boolen=True)

    def set_ui_enabled(self, enabled=False, role='full_control'):
        self.is_unlocked = bool(enabled and role in ('modify', 'full_control', '__ADMIN__'))

        widget_types = [
            QtWidgets.QPushButton, 
            QtWidgets.QLineEdit, 
            QtWidgets.QComboBox, 
            QtWidgets.QSpinBox, 
            QtWidgets.QDoubleSpinBox, 
            QtWidgets.QTableView,
            QtWidgets.QCheckBox, 
            QtWidgets.QRadioButton
        ]

        # 1. Nếu khóa toàn bộ (enabled=False) hoặc quyền read_only
        if not enabled or role == 'read_only':
            for widget_type in widget_types:
                for widget in self.uic.centralwidget.findChildren(widget_type):
                    if widget != self.uic.pushButton_edit_params:
                        widget.setEnabled(False)
            self.uic.pushButton_edit_params.setEnabled(True)
            if hasattr(self.uic, 'pushButton_config_history') and self.uic.pushButton_config_history:
                self.uic.pushButton_config_history.setEnabled(False)
            if hasattr(self, 'slider_controller') and self.slider_controller:
                self.slider_controller.popup.hide()
            if hasattr(self, '_update_runtime_ui'):
                self._update_runtime_ui()
            return

        # 2. Nếu quyền modify: Chỉ thao tác điều chỉnh các thông số trong tableView và lưu dữ liệu
        if role == 'modify':
            # Khóa toàn bộ widget con trước
            for widget_type in widget_types:
                for widget in self.uic.centralwidget.findChildren(widget_type):
                    if widget != self.uic.pushButton_edit_params:
                        widget.setEnabled(False)

            # Chỉ mở khóa TableView và nút Lưu dữ liệu bảng
            if hasattr(self.uic, 'tableView'):
                self.uic.tableView.setEnabled(True)
            if hasattr(self.uic, 'pushButton_save_data'):
                self.uic.pushButton_save_data.setEnabled(True)
            if hasattr(self.uic, 'pushButton_load_parameters'):
                self.uic.pushButton_load_parameters.setEnabled(True)
            if hasattr(self.uic, 'pushButton_config_history') and self.uic.pushButton_config_history:
                self.uic.pushButton_config_history.setEnabled(True)
            self.uic.pushButton_edit_params.setEnabled(True)
            if hasattr(self, '_update_runtime_ui'):
                self._update_runtime_ui()
            return

        # 3. Nếu quyền full_control hoặc Administrator: Mở toàn bộ các đối tượng
        if role in ('full_control', '__ADMIN__'):
            for widget_type in widget_types:
                for widget in self.uic.centralwidget.findChildren(widget_type):
                    if widget != self.uic.pushButton_edit_params:
                        widget.setEnabled(True)
            self.uic.pushButton_edit_params.setEnabled(True)
            if hasattr(self.uic, 'pushButton_config_history') and self.uic.pushButton_config_history:
                self.uic.pushButton_config_history.setEnabled(True)
            if hasattr(self, '_update_runtime_ui'):
                self._update_runtime_ui()
            return

    def lock_gui(self, cursor, connect_db, method=False, boolen=False):
        if not method:
            self.set_ui_enabled(enabled=False, role='read_only')
            self.is_unlocked = False
            self.current_role = None
            self.current_user = None
            if hasattr(self.uic, 'pushButton_edit_params'):
                self.uic.pushButton_edit_params.setText("Edit Parameters")
            return True

        try:
            from module_3.auth_dialog import EnterpriseAuthDialog
            dlg = EnterpriseAuthDialog(
                cursor=cursor,
                parent=self._get_top_level_window(),
                system_context="Cấu Hình Tham Số Mô Hình (Model Options)"
            )
            try:
                accepted = (dlg.exec_() == QtWidgets.QDialog.Accepted)
                auth_result = dlg.get_auth_result() if accepted else (False, None, None)
            finally:
                dlg.hide()
                dlg.setParent(None)
                dlg.deleteLater()
            if accepted:
                is_auth, username, role = auth_result
                if not is_auth:
                    return False

                self.current_user = username
                self.current_role = role

                # ─────────────────────────────────────────────────────────────
                # PHÂN QUYỀN HỆ THỐNG:
                # ─────────────────────────────────────────────────────────────
                
                if role == "read_only":
                    self.is_unlocked = False
                    self.set_ui_enabled(enabled=False, role="read_only")
                    self.uic.pushButton_edit_params.setText("Edit Parameters")
                    QtWidgets.QMessageBox.warning(
                        self.uic.centralwidget,
                        "Quyền hạn bị giới hạn (Read Only)",
                        f"Tài khoản '{username}' có quyền hạn [read_only] (Chỉ xem).\n\n"
                        "Hệ thống không cho phép thực hiện thao tác hay chỉnh sửa thông số!\n"
                        "Tất cả các đối tượng tiếp tục được giữ ở trạng thái KHÓA."
                    )
                    return False

                elif role == "modify":
                    self.is_unlocked = True
                    self.set_ui_enabled(enabled=True, role="modify")
                    self.uic.pushButton_edit_params.setText("Lock Edit")
                    QtWidgets.QMessageBox.information(
                        self.uic.centralwidget,
                        "Mở khóa thành công (Quyền Modify)",
                        f"Xác thực thành công cho tài khoản '{username}' [Quyền: Modify].\n\n"
                        "Bạn chỉ được phép hiệu chỉnh các thông số trong Bảng thông số (TableView) và Lưu dữ liệu.\n"
                        "Các nhóm cấu hình khác (Weights, Camera, Thư mục lưu ảnh...) vẫn được bảo vệ khóa an toàn."
                    )
                    return True

                # 3. Trường hợp full_control hoặc Master Administrator: Mở toàn bộ
                elif role in ("full_control", "__ADMIN__"):
                    self.is_unlocked = True
                    self.set_ui_enabled(enabled=True, role="full_control")
                    self.uic.pushButton_edit_params.setText("Lock Edit")
                    QtWidgets.QMessageBox.information(
                        self.uic.centralwidget,
                        "Mở khóa thành công (Full Control)",
                        f"Xác thực thành công cho tài khoản '{username}' [Toàn quyền].\n\n"
                        "Toàn bộ các đối tượng điều khiển và cấu hình hệ thống đã được MỞ KHÓA."
                    )
                    return True
                else:
                    self.is_unlocked = False
                    self.set_ui_enabled(enabled=False, role="read_only")
                    return False
            else:
                return False
        except Exception as e:
            print("Error in lock_gui (handle_option_models):", e)
            import traceback
            traceback.print_exc()
            QtWidgets.QMessageBox.critical(None, "Lỗi xác thực", str(e))
            return False

    def browse_file(self):
            options = QtWidgets.QFileDialog.Options()
            self.file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
                None,
                "Chọn file",
                "",
                "PyTorch Model (*.pt);;Tất cả các file (*)",
                options=options
            )
            if self.file_path:
                self.uic.lineEdit_weight_pytorch.setText(self.file_path)

    def browse_file_detect(self):
        options = QtWidgets.QFileDialog.Options()
        self.file_path_detect, _ = QtWidgets.QFileDialog.getOpenFileName(
            None,
            "Chọn file",
            "",
            "Hình ảnh (*.jpg *.png *.bmp);;Tất cả các file (*)",
            options=options
        )
        if self.file_path_detect:
            size = self.uic.label_5.size()
            width, height = size.width(), size.height()
            self.uic.lineEdit_weight_tensorrt.setText(self.file_path_detect)

            image = cv2.imread(self.file_path_detect)
            image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            image = cv2.resize(image, (width, height))

            qimage = QtGui.QImage(image.data, image.shape[1], image.shape[0], image.strides[0], QtGui.QImage.Format_RGB888)
            pixmap = QtGui.QPixmap.fromImage(qimage)
            self.uic.label_5.setPixmap(pixmap)

    def browse_folder_activity_history(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self.uic.lineEdit_data_change.setText(folder)

    def browse_file_engine_tensorrt(self):
            options = QtWidgets.QFileDialog.Options()
            self.file_path_engine_tensorrt, _ = QtWidgets.QFileDialog.getOpenFileName(
                None,
                "Chọn file",
                "",
                "Engine TensorRT (*.engine);;Tất cả các file (*)",
                options=options
            )
            if self.file_path_engine_tensorrt:
                self.uic.lineEdit_weight_tensorrt.setText(self.file_path_engine_tensorrt)

    def browse_file_classes(self):
        options = QtWidgets.QFileDialog.Options()
        self.file_path_classes, _ = QtWidgets.QFileDialog.getOpenFileName(
            None,
            "Chọn file",
            "",
            "Classes (*.txt);;Tất cả các file (*)",
            options=options
        )
        if self.file_path_classes:
            self.uic.lineEdit_classes_txt.setText(self.file_path_classes)
    

    def browse_folder_ng_img_original(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self.uic.lineEdit_NG_image_original.setText(folder)

    def browse_folder_ng_img_detected(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self.uic.lineEdit_NG_image_detected.setText(folder)

    def browse_folder_ok_img_original(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self.uic.lineEdit_OK_image_original.setText(folder)

    def browse_folder_ok_img_detected(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self.uic.lineEdit_OK_image_detected.setText(folder)

    def browse_folder_image_logging(self):
            folder = QFileDialog.getExistingDirectory(
                None,
                "Select Folder",
                "",
                QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
            )
            if folder:
                self._folder_image_logging = folder
                if hasattr(self.uic, 'lineEdit_logging_image') and self.uic.lineEdit_logging_image is not None:
                    self.uic.lineEdit_logging_image.setText(folder)
    

    def detect_img(self):
        if not self.file_path_detect:
            QMessageBox.warning(None, "Cảnh báo4", "Vui lòng chọn file trước.")
            return
        t1 = time.time()
        size = self.uic.label_5.size()
        width_widget, height_widget = size.width(), size.height()
        image = cv2.imread(self.file_path_detect) 
        result_image_rgb,flag = self.engine(image,width_widget,height_widget)
        if flag:
            cv2.putText(result_image_rgb, 'RESULT:OK',(10, 50),cv2.FONT_HERSHEY_COMPLEX,  0.5,(0,255,0),1)
        else:
            cv2.putText(result_image_rgb, 'RESULT:NG',(10, 50),cv2.FONT_HERSHEY_COMPLEX,  0.5,(0,0,255),1)
        t2 = time.time()
        cv2.putText(result_image_rgb, f"Time: {t2-t1:.3f} s", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        qimage = QtGui.QImage(result_image_rgb.data, result_image_rgb.shape[1], result_image_rgb.shape[0], result_image_rgb.strides[0], QtGui.QImage.Format_RGB888)
        pixmap = QtGui.QPixmap.fromImage(qimage)
        self.uic.label_5.setPixmap(pixmap)

    def save_parameter_before_load_weight(self):
        model = self.uic.model
        model_column = self.uic.model_column
        label_col_index = model_column.index(self.keys_mapping[0])
        for row in range(model.rowCount()): 
            label_item = model.item(row, label_col_index)
            if label_item is None:
                continue
            label_text = label_item.text().strip()
            row_data = {}
            for col in range(model.columnCount()): 
                item = model.item(row, col)
                if item is not None:
                    if item.isCheckable():
                        value = item.checkState() == Qt.Checked
                    else:
                        value = item.text()
                    row_data[model_column[col]] = value
            row_data[self.keys_mapping[0]] = label_text
            self.list_layer.append(row_data)
        _log.info("Save parameter before load weight successfully")
        return self.list_layer

    def sync_model_to_main_core(self):
        """Đồng bộ trực tiếp model_loader, path_object mới nạp vào main_core / CameraTabManager / built_in_objects."""
        try:
            main_mgr = self.main_core or Process_Model.main_core
            if main_mgr and hasattr(main_mgr, 'update_model_loader_for_processor'):
                return main_mgr.update_model_loader_for_processor(self)
            else:
                _log.warning("Process_Model.sync_model_to_main_core: Chưa có tham chiếu main_core/CameraTabManager.")
                return False
        except Exception as e:
            _log.exception("Process_Model.sync_model_to_main_core failed: %s", e)
            return False

    def load_model(self):
        weight_input = self.uic.lineEdit_weight_pytorch.text().strip()
        if not weight_input:
            QMessageBox.warning(None, "Cảnh báo5", "Vui lòng chọn file trước.")
            return

        if not os.path.isabs(weight_input):
            self.file_path = os.path.join(WEIGHTS_DIR, weight_input)
        else:
            if not os.path.exists(weight_input):
                # Fallback: Nếu CSDL cũ lưu path tuyệt đối từ máy khác, ta tự sửa lại thành path chuẩn của máy mới
                basename = os.path.basename(weight_input)
                self.file_path = os.path.join(WEIGHTS_DIR, basename)
            else:
                self.file_path = weight_input
            
        source_model = self.uic.comboBox_source.currentText()
        task_model = self.uic.comboBox_source_task.currentText()

        model_runtime = self.uic.comboBox_model_runtime.currentText()
        device = self.uic.comboBox_device_gpu.currentText()
        try:
            cur_sz = int(self.uic.comboBox_imgsz.currentText() or 640) if hasattr(self.uic, 'comboBox_imgsz') else 640
        except Exception:
            cur_sz = 640
        try:
            cur_conf = int(self.uic.spinBox_confidenc_score.value()) / 100.0 if hasattr(self.uic, 'spinBox_confidenc_score') else 0.25
        except Exception:
            cur_conf = 0.25

        factory_result = YoloFactory.load_model(
            source_model, task_model, model_runtime, self.file_path, device,
            imgsz=cur_sz, conf=cur_conf
        )

        if factory_result.get("success"):
            self.path_object = factory_result.get("path_object")
            self.model_loader = factory_result.get("model_loader")
            self.result_model = factory_result.get("result_model")
            self.model = self.model_loader

            self.use_model()
                
            self.populateTable()
            _log.info(f"Load model {source_model} successfully")

            weight_filename = os.path.basename(self.file_path) if self.file_path else os.path.basename(weight_input)
            if hasattr(self.uic, 'groupBox_table') and weight_filename:
                self.uic.groupBox_table.setTitle(f"Model List / Parameters [🟡 {weight_filename}]")

            if hasattr(self.uic, '_cached_model_config'):
                self.uic._cached_model_config = None

            # Cập nhật ngay lập tức model_loader mới vào hệ thống (CameraTabManager / built_in_objects)
            self.sync_model_to_main_core()

            if torch.cuda.is_available():
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass
            import gc
            gc.collect()

            QMessageBox.information(
                None,
                "Thành Công",
                f"Đã load thành công model:\n{weight_filename}\n\n"
                f"Model mới đã được nạp trực tiếp vào hệ thống"
            )
        else:
            error_msg = factory_result.get("error_msg", "Không rõ nguyên nhân.")
            _log.warning(f"Lỗi tải model: {error_msg}")
            QMessageBox.critical(None, "Lỗi Tải Model", f"Không thể tải model:\n{error_msg}")
            return
        
    def populateTable(self):
        if hasattr(self.uic, '_cached_model_config'):
            self.uic._cached_model_config = None
        if hasattr(self, 'slider_controller') and self.slider_controller:
            self.slider_controller.popup.hide()
        self.uic.model.removeRows(0, self.uic.model.rowCount())
        if isinstance(self.model.names, list) or isinstance(self.model.names, dict):
            self._setup_table_delegates()
            for label in (self.model.names if isinstance(self.model.names, list) else self.model.names.values()):
                row_items = self.create_table_row_items(str(label))
                self.uic.model.appendRow(row_items)
            self._setup_column_widths()
            self.format_all_table_items()
        _log.info("Populate table successfully")
        
        
    def save_values_injection_safe(self, cursor, connector):
        try:
            row_count = self.uic.model.rowCount()
            col_count = self.uic.model.columnCount()
            list_insert = []
            for row in range(row_count):
                row_data = {}
                is_empty_row = True
                for col in range(col_count):
                    header = self.uic.model_column[col] 
                    item = self.uic.model.item(row, col)
                    if item is not None:
                        if item.isCheckable():
                            value = item.checkState() == Qt.Checked
                        else:
                            value = item.text().strip()
                            if value:
                                is_empty_row = False
                        row_data[header] = value
                    else:
                        row_data[header] = None
                if not is_empty_row:
                    list_insert.append(row_data)

            # -------------------------------------------------------------------------
            # KIỂM SOÁT DỮ LIỆU ĐẦU VÀO TRƯỚC KHI THỰC HIỆN BẤT KỲ THAO TÁC CSDL NÀO
            # Nếu có lỗi (tiền tố thanh ghi, kiểu số nguyên, confidence), báo lỗi ngay và DỪNG!
            # -------------------------------------------------------------------------
            VALID_PLC_PREFIXES = ("DM", "MR", "R", "T", "C")
            if list_insert:
                for row_idx, row_dict in enumerate(list_insert):
                    label_name = row_dict.get(self.keys_mapping[0], f"Hàng {row_idx + 1}")
                    is_enabled = bool(row_dict.get(self.keys_mapping[1], False)) if len(self.keys_mapping) > 1 else bool(row_dict.get("Enable", False))

                    if "Register" in row_dict:
                        val = row_dict["Register"]
                        val_str = str(val).strip().upper() if val is not None else ""

                        # Bắt buộc kiểm tra nếu nhãn đang Enable HOẶC người dùng có nhập dữ liệu vào ô Register
                        if is_enabled or val_str:
                            match = re.match(r'^(DM|MR|R|T|C)\s*(\d+(\.\d+)?)$', val_str)
                            if not match:
                                QMessageBox.warning(
                                    None,
                                    "Lỗi Nhập Liệu",
                                    f"Dòng {row_idx + 1} (Nhãn '{label_name}'): Cột 'Register' có giá trị '{val_str or 'để trống'}' không hợp lệ!\n\n"
                                    f"Thanh ghi PLC bắt buộc phải bắt đầu bằng một trong các tiền tố: DM, MR, R, T, C kèm theo số địa chỉ.\n"
                                    f"(Ví dụ hợp lệ: DM1000, MR50, R20, T0, C1)"
                                )
                                return
                            row_dict["Register"] = f"{match.group(1)}{match.group(2)}"
                        else:
                            row_dict["Register"] = ""

                    for val_col in ["Value State", "Value OK", "Value NG", "Value"]:
                        if val_col in row_dict:
                            val = row_dict[val_col]
                            if val is not None and str(val).strip() != "":
                                if not str(val).lstrip('-').isdigit():
                                    QMessageBox.warning(None, "Lỗi Nhập Liệu", f"Dòng {row_idx + 1} (Nhãn '{label_name}'): Cột '{val_col}' phải là số nguyên.")
                                    return

                    if "Confidence" in row_dict:
                        val = row_dict["Confidence"]
                        if val is not None and str(val).strip() != "":
                            if not str(val).lstrip('-').isdigit() or not (0 <= int(val) <= 100):
                                QMessageBox.warning(None, "Lỗi Nhập Liệu", f"Dòng {row_idx + 1} (Nhãn '{label_name}'): Cột 'Confidence' phải là số nguyên từ 0 đến 100.")
                                return

                    for size_col in ["Min Width", "Max Width", "Min Height", "Max Height"]:
                        if size_col in row_dict:
                            val = row_dict[size_col]
                            if val is not None and str(val).strip() != "":
                                if not str(val).lstrip('-').isdigit():
                                    QMessageBox.warning(None, "Lỗi Nhập Liệu", f"Dòng {row_idx + 1} (Nhãn '{label_name}'): Cột '{size_col}' phải là số nguyên (không chứa dấu thập phân hoặc chữ).")
                                    return

            cursor.execute("""
                SELECT id FROM NUMS_MODEL
                WHERE camera_id = %s AND nums_model = %s
            """, (self.uic.comboBox_camera_id.currentText(), self.uic.comboBox_model_id.currentText()))

            result = cursor.fetchone()
            if not result:
                raise ValueError("Không tìm thấy model_id tương ứng.")
            
            _log.info("Find model_id successfully")

            model_id = result[0]

            # ─────────────────────────────────────────────────────────────
            # HỎI LÝ DO THAY ĐỔI (BẮT BUỘC >= 3 KÝ TỰ THEO QUY CHUẨN AUDIT TRAIL)
            # ─────────────────────────────────────────────────────────────
            from module_3.change_reason_dialog import ChangeReasonDialog
            from module_3.config_version_manager import save_snapshot

            curr_user = getattr(self, 'current_user', None) or 'Admin'
            curr_role = getattr(self, 'current_role', None) or 'full_control'
            cam_text = self.uic.comboBox_camera_id.currentText()
            model_text = self.uic.comboBox_model_id.currentText()
            context_str = f"Camera: {cam_text} | Model: {model_text} (Tham số nhãn & Model Weights)"

            reason_dlg = ChangeReasonDialog(
                current_user=curr_user,
                current_role=curr_role,
                context_info=context_str,
                parent=self._get_top_level_window()
            )
            try:
                if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
                    _log.info("Người dùng đã hủy lưu thông số (Không nhập lý do thay đổi)")
                    return
                change_reason, is_golden = reason_dlg.get_reason_and_golden()
            finally:
                reason_dlg.hide()
                reason_dlg.setParent(None)
                reason_dlg.deleteLater()
            weight_path_input = self.uic.lineEdit_weight_pytorch.text().strip()
            if weight_path_input and not os.path.isabs(weight_path_input):
                full_weight_path = os.path.join(WEIGHTS_DIR, weight_path_input)
            else:
                full_weight_path = weight_path_input
            weight_filename_for_db = ""
            if full_weight_path and full_weight_path.endswith('.pt'):
                if os.path.exists(full_weight_path):
                    try:
                        hasher = hashlib.md5()
                        with open(full_weight_path, 'rb') as f:
                            for chunk in iter(lambda: f.read(8192), b""):
                                hasher.update(chunk)
                        file_hash = hasher.hexdigest()[:8]
                        
                        original_name = os.path.basename(full_weight_path)
                        if original_name.startswith(f"{file_hash}_"):
                            weight_filename_for_db = original_name
                        else:
                            weight_filename_for_db = f"{file_hash}_{original_name}"
                            
                        target_path = os.path.join(WEIGHTS_DIR, weight_filename_for_db)
                        
                        if os.path.abspath(full_weight_path) != os.path.abspath(target_path):
                            shutil.copy2(full_weight_path, target_path)
                            _log.info("Smart-copied weight to %s", target_path)
                    except Exception as e:
                        _log.error("Failed to smart-copy weight: %s", e)
                            
            conf = self.uic.spinBox_confidenc_score.value()
            size = self.uic.comboBox_imgsz.currentText()
            activity_history = self.uic.lineEdit_data_change.text().strip()
            device_load_model = self.uic.comboBox_device_gpu.currentText()
            source_model = self.uic.comboBox_source.currentText()
            task_model = self.uic.comboBox_source_task.currentText()
            model_runtime = self.uic.comboBox_model_runtime.currentText()
            weight_tensorrt_path = self.uic.lineEdit_weight_tensorrt.text().strip()
            classes_file_path = self.uic.lineEdit_classes_txt.text().strip()
            iou_value = self.uic.spinBox_iou.value()
            max_detections = self.uic.spinBox_max_detection.value()
            image_format = self.uic.Image_format.currentText().strip() if hasattr(self.uic, 'Image_format') else 'PNG'
            folder_ng_original_path = self.uic.lineEdit_NG_image_original.text().strip()
            save_ng_original = self.uic.checkBox_NG_image_original.isChecked()
            folder_ng_detected_path = self.uic.lineEdit_NG_image_detected.text().strip()
            save_ng_detected = self.uic.checkBox_NG_image_detected.isChecked()
            folder_ok_original_path = self.uic.lineEdit_OK_image_original.text().strip()
            save_ok_original = self.uic.checkBox_OK_image_original.isChecked()
            folder_ok_detected_path = self.uic.lineEdit_OK_image_detected.text().strip()
            save_ok_detected = self.uic.checkBox_OK_image_detected.isChecked()
            if hasattr(self.uic, 'lineEdit_logging_image') and self.uic.lineEdit_logging_image is not None:
                folder_image_logging = self.uic.lineEdit_logging_image.text().strip()
            else:
                folder_image_logging = str(getattr(self, '_folder_image_logging', '') or '')
            
            try:
                cursor.execute("SHOW COLUMNS FROM WEIGHTS LIKE 'Image_format'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE WEIGHTS ADD COLUMN Image_format VARCHAR(255) DEFAULT 'PNG' AFTER Max_Detections")
            except Exception:
                pass
            # Tự động đồng bộ và nâng cấp cấu trúc bảng PARAMETERSET nếu CSDL cũ chưa có các cột mới
            try:
                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_State'")
                if not cursor.fetchone():
                    cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value'")
                    if cursor.fetchone():
                        cursor.execute("ALTER TABLE PARAMETERSET CHANGE COLUMN `Value` `Value_State` INT DEFAULT 0")
                    else:
                        cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_State` INT DEFAULT 0 AFTER `Assign_Value`")

                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_OK'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_OK` INT DEFAULT 0 AFTER `Value_State`")

                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_NG'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_NG` INT DEFAULT 0 AFTER `Value_OK`")
            except Exception as _e_mig:
                _log.warning("Kiểm tra tự động nâng cấp cột PARAMETERSET: %s", _e_mig)


            cursor.execute(
                    f"DELETE FROM WEIGHTS WHERE model_id = %s",
                    (model_id,),
                )
   
            if weight_filename_for_db and weight_filename_for_db.endswith('.pt'):
                cursor.execute("""
                    INSERT IGNORE INTO WEIGHTS
                    (Weight_Path, Activity_History_Path, Conf_Value, Size_Value, Device, Source, Task, Model_Runtime, Weight_TensorRT_Path, Classes_File_Path, IOU_Value, Max_Detections, Image_format, Folder_NG_Original_Path, Save_NG_Original, Folder_NG_Detected_Path, Save_NG_Detected, Folder_OK_Original_Path, Save_OK_Original, Folder_OK_Detected_Path, Save_OK_Detected, Folder_Image_Logging, model_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (weight_filename_for_db, activity_history, conf, size, device_load_model, source_model, task_model, model_runtime, weight_tensorrt_path, classes_file_path, iou_value, max_detections, image_format, folder_ng_original_path, save_ng_original, folder_ng_detected_path, save_ng_detected, folder_ok_original_path, save_ok_original, folder_ok_detected_path, save_ok_detected, folder_image_logging, model_id))

            cursor.execute(
                    f"DELETE FROM PARAMETERSET WHERE model_id = %s",
                    (model_id,),
                )

            if list_insert:
                param_fields = list(COLUMN_MAPPING.values())
                sql = f"""
                    INSERT IGNORE INTO PARAMETERSET 
                    ({', '.join(param_fields)}, model_id)
                    VALUES ({', '.join(['%s'] * (len(param_fields) + 1))})
                """

                for row_dict in list_insert:
                    values = []
                    for ui_col in COLUMN_MAPPING.keys():
                        v = row_dict.get(ui_col, None)
                        if ui_col in ("Value State", "Value OK", "Value NG") and (v == "" or (v is not None and str(v).strip() == "")):
                            v = None
                        values.append(v)
                    values.append(model_id)
                    cursor.execute(sql, values)

            connector.connection.commit()

            # ─────────────────────────────────────────────────────────────
            # GHI NHẬN SNAPSHOT AUDIT TRAIL VÀ TÍNH TOÁN DIFF
            # ─────────────────────────────────────────────────────────────
            try:
                save_snapshot(
                    cursor=cursor,
                    connection=connector.connection,
                    scope_category='MODEL_PARAMS',
                    change_reason=change_reason,
                    changed_by=curr_user,
                    camera_id=cam_text,
                    model_id=model_id,
                    user_role=curr_role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                _log.error("Không thể ghi snapshot MODEL_PARAMS: %s", e_snap)

            if hasattr(self.uic, 'groupBox_table'):
                w_name = weight_filename_for_db or (os.path.basename(self.file_path) if self.file_path else "")
                if w_name:
                    self.uic.groupBox_table.setTitle(f"Model List / Parameters [🟢 {w_name}]")

            _log.info("Save parameter successfully")
            QMessageBox.information(None, "Thành công", "Lưu thông số và ghi nhận lịch sử thay đổi thành công!")

        except Error as e:
            connector.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")
            _log.error("Save parameter failed: %s", e)

        except Exception as e:
            connector.connection.rollback()
            QMessageBox.critical(None, "Lỗi không xác định", str(e))
            _log.error("Save parameter failed: %s", e)

    def open_config_history(self, cursor=None, connector=None):
        """Mở cửa sổ Lịch Sử Cấu Hình, So Sánh Diff & Rollback cho Model & Bảng Nhãn."""
        cur = cursor or getattr(self, 'cursor', None)
        conn = connector or getattr(self, 'connect_db', None)
        raw_conn = getattr(conn, 'connection', conn)
        
        if not cur or not raw_conn:
            QMessageBox.warning(None, "Cảnh báo", "Chưa kết nối cơ sở dữ liệu để xem lịch sử cấu hình!")
            return

        from module_3.config_history_dialog import ConfigHistoryDialog

        cam_text = self.uic.comboBox_camera_id.currentText()
        model_text = self.uic.comboBox_model_id.currentText()
        model_id = self.model_id or self.get_current_model_id()

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'

        dlg = ConfigHistoryDialog(
            cursor=cur,
            connection=raw_conn,
            current_user=curr_user,
            current_role=curr_role,
            initial_category='MODEL_PARAMS',
            initial_camera_id=cam_text,
            initial_model_id=model_id,
            parent=self._get_top_level_window()
        )
        try:
            accepted = (dlg.exec_() == QtWidgets.QDialog.Accepted)
        finally:
            dlg.hide()
            dlg.setParent(None)
            dlg.deleteLater()
        if accepted:
            # Nếu vừa thực hiện Rollback, tự động tải lại bảng dữ liệu giao diện
            self.load_data_injection_safe()

    def load_data_injection_safe(self):
        model = self.uic.model
        model_column = self.uic.model_column
        label_col_index = model_column.index(self.keys_mapping[0])

        for row in range(model.rowCount()):
            label_item = model.item(row, label_col_index)
            if label_item is None:
                continue
            label_text = label_item.text().strip()
            for param_dict in self.list_layer:
                if param_dict[self.keys_mapping[0]] == label_text:
                    row_items = self.create_table_row_items(label_text, param_dict)
                    for col, item in enumerate(row_items):
                        model.setItem(row, col, item)

        self.format_all_table_items()
        _log.info("Load parameter successfully")
            
    def assign_values(self,model,camera,code):  
        self.camera_name = str(camera)
        self.item_code = str(code)
        self.model_number = model
        self.uic.comboBox_line_code_id.clear()
        self.uic.comboBox_camera_id.clear()
        self.uic.comboBox_model_id.clear()
        self.uic.comboBox_line_code_id.addItem(str(code))
        self.uic.comboBox_camera_id.addItem(str(camera))
        self.uic.comboBox_model_id.addItem(str(model))

    def collect_device(self):
        devices = torch.cuda.device_count()
        for i in range(devices):
            self.uic.comboBox_device_gpu.addItem(f'cuda:{i}-{torch.cuda.get_device_name(i)}')

    def use_model(self):
        """Tự động bind hàm xử lý ảnh từ bất cứ phiên bản YOLO nào (V5, V8...) được load."""
        if self.result_model is not None and hasattr(self.result_model, 'run_model'):
            self.process_image_func = self.result_model.run_model
            if hasattr(self.result_model, 'warmup') and hasattr(self.uic, 'comboBox_imgsz'):
                try:
                    cur_sz = int(self.uic.comboBox_imgsz.currentText() or 640)
                    cur_conf = int(self.uic.spinBox_confidenc_score.value()) / 100.0 if hasattr(self.uic, 'spinBox_confidenc_score') else 0.25
                    self.result_model.warmup(imgsz=cur_sz, conf=cur_conf)
                except Exception as e:
                    _log.debug("Warmup during use_model: %s", e)
            print('activated by run_model')
        else:
            self.process_image_func = None
            _log.warning("result_model is missing or does not have a run_model method")
        
    def load_parameter_injection_safe(self, camera_id, model, cursor, connect_db, tabWidget, ui_instances):
        try:
            self.camera_id = camera_id
            self.model_number = model
            self.cursor = cursor
            self.connect_db = connect_db
            self.model_id = self.get_current_model_id()
            self.load_task_calculator_config()

            try:
                cursor.execute("SHOW COLUMNS FROM WEIGHTS LIKE 'Image_format'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE WEIGHTS ADD COLUMN Image_format VARCHAR(255) DEFAULT 'PNG' AFTER Max_Detections")
            except Exception:
                pass
            # Tự động đồng bộ và nâng cấp cấu trúc bảng PARAMETERSET nếu CSDL cũ chưa có các cột mới
            try:
                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_State'")
                if not cursor.fetchone():
                    cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value'")
                    if cursor.fetchone():
                        cursor.execute("ALTER TABLE PARAMETERSET CHANGE COLUMN `Value` `Value_State` INT DEFAULT 0")
                    else:
                        cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_State` INT DEFAULT 0 AFTER `Assign_Value`")

                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_OK'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_OK` INT DEFAULT 0 AFTER `Value_State`")

                cursor.execute("SHOW COLUMNS FROM PARAMETERSET LIKE 'Value_NG'")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE PARAMETERSET ADD COLUMN `Value_NG` INT DEFAULT 0 AFTER `Value_OK`")
            except Exception as _e_mig:
                _log.warning("Kiểm tra tự động nâng cấp cột PARAMETERSET: %s", _e_mig)


            weight_path = None
            cursor.execute("""
                SELECT Weight_Path, Activity_History_Path ,Conf_Value, Size_Value, Device,Source,Task,
                Model_Runtime, Weight_TensorRT_Path, Classes_File_Path, IOU_Value, Max_Detections, Image_format, Folder_NG_Original_Path, Save_NG_Original, Folder_NG_Detected_Path, Save_NG_Detected, Folder_OK_Original_Path, Save_OK_Original, Folder_OK_Detected_Path, Save_OK_Detected, Folder_Image_Logging
                FROM WEIGHTS
                WHERE model_id = (SELECT id FROM NUMS_MODEL WHERE camera_id = %s AND nums_model = %s)
            """, (camera_id, model))
            result = cursor.fetchall()

            if result:
                weight_db_val, activity_history, conf_value, size_value, device, source, task, model_runtime, weight_tensorrt_path, classes_file_path, iou_value, max_detections, image_format, folder_ng_original_path, save_ng_original, folder_ng_detected_path, save_ng_detected, folder_ok_original_path, save_ok_original, folder_ok_detected_path, save_ok_detected, folder_image_logging = result[0]
                
                weight_path = ""
                weight_filename = ""
                if weight_db_val and weight_db_val.endswith('.pt'):
                    weight_filename = os.path.basename(weight_db_val)
                    weight_path = os.path.join(WEIGHTS_DIR, weight_filename)
                    # Tính năng migrate: Tự động copy file từ path cũ sang folder mới nếu chưa có
                    if not os.path.exists(weight_path) and os.path.exists(weight_db_val):
                        try:
                            shutil.copy2(weight_db_val, weight_path)
                            _log.info("Migrated weight to %s", weight_path)
                        except Exception:
                            pass
                self.uic.lineEdit_weight_pytorch.setText(weight_filename)
                self.uic.spinBox_confidenc_score.setValue(conf_value)
                self.uic.comboBox_imgsz.setCurrentText(str(size_value))
                self.uic.lineEdit_data_change.setText(activity_history)
                self.uic.comboBox_device_gpu.setCurrentText(device)
                source_norm = YoloFactory.normalize_source(source)
                task_norm = YoloFactory.normalize_task(task)
                self.uic.comboBox_source.setCurrentText(source_norm)
                self.uic.comboBox_source_task.setCurrentText(task_norm)
                self.uic.comboBox_model_runtime.setCurrentText(model_runtime)
                self.uic.lineEdit_weight_tensorrt.setText(weight_tensorrt_path)
                self.uic.lineEdit_classes_txt.setText(classes_file_path)
                self.uic.spinBox_iou.setValue(iou_value)
                self.uic.spinBox_max_detection.setValue(max_detections)
                if image_format and hasattr(self.uic, 'Image_format'):
                    self.uic.Image_format.setCurrentText(str(image_format))
                self.uic.lineEdit_NG_image_original.setText(folder_ng_original_path)
                self.uic.checkBox_NG_image_original.setChecked(save_ng_original)
                self.uic.lineEdit_NG_image_detected.setText(folder_ng_detected_path)
                self.uic.checkBox_NG_image_detected.setChecked(save_ng_detected)
                self.uic.lineEdit_OK_image_original.setText(folder_ok_original_path)
                self.uic.checkBox_OK_image_original.setChecked(save_ok_original)
                self.uic.lineEdit_OK_image_detected.setText(folder_ok_detected_path)
                self.uic.checkBox_OK_image_detected.setChecked(save_ok_detected)
                self._folder_image_logging = str(folder_image_logging or '')
                if hasattr(self.uic, 'lineEdit_logging_image') and self.uic.lineEdit_logging_image is not None:
                    self.uic.lineEdit_logging_image.setText(self._folder_image_logging)

                # Gọi Factory xử lý toàn bộ logic khởi tạo Model (kèm chạy detect ảnh đen theo đúng imgsz/conf)
                try:
                    cur_sz = int(size_value) if size_value else 640
                except Exception:
                    cur_sz = 640
                try:
                    cur_conf = int(conf_value) / 100.0 if conf_value is not None else 0.25
                except Exception:
                    cur_conf = 0.25
                factory_result = YoloFactory.load_model(
                    source_norm, task_norm, model_runtime, weight_path, device,
                    imgsz=cur_sz, conf=cur_conf
                )
                if factory_result.get("success"):
                    self.path_object = factory_result.get("path_object")
                    self.model_loader = factory_result.get("model_loader")
                    self.result_model = factory_result.get("result_model")
                    # Liên kết logic xử lý image inference vào self.process_image_func
                    self.use_model()
                    weight_filename = os.path.basename(weight_path) if weight_path else ""
                    if hasattr(self.uic, 'groupBox_table') and weight_filename:
                        self.uic.groupBox_table.setTitle(f"Model List / Parameters [🟢 {weight_filename}]")
                else:
                    if factory_result.get("error_msg"):
                        _log.warning(factory_result.get("error_msg"))

        except Error as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")
            return

        try:
            reverse_column_map = {v: k for k, v in COLUMN_MAPPING.items()}

            db_columns = list(COLUMN_MAPPING.values())
            cursor.execute(f"""
                SELECT {', '.join(db_columns)}
                FROM PARAMETERSET
                WHERE model_id = (SELECT id FROM NUMS_MODEL WHERE camera_id = %s AND nums_model = %s)
            """, (camera_id, model))
            result = cursor.fetchall()
            if result:
                if hasattr(self.uic, '_cached_model_config'):
                    self.uic._cached_model_config = None
                self.uic.model.removeRows(0, self.uic.model.rowCount())
                
                # Check an toàn tránh lỗi 'NoneType' object has no attribute 'names'
                if self.model_loader is not None and hasattr(self.model_loader, 'names'):
                    for label_name in (self.model_loader.names if isinstance(self.model_loader.names, list) else self.model_loader.names.values()):
                        for row_data in result:
                            if str(row_data[db_columns.index(list(COLUMN_MAPPING.values())[0])]) == str(label_name):
                                custom_vals = {}
                                for ui_col in self.uic.model_column:
                                    db_col = COLUMN_MAPPING[ui_col]
                                    db_value = row_data[db_columns.index(db_col)]
                                    custom_vals[ui_col] = db_value
                                row_items = self.create_table_row_items(str(label_name), custom_vals)
                                self.uic.model.appendRow(row_items)   
                    self._setup_table_delegates()
                    self._setup_column_widths()
                    self.format_all_table_items()
                else:
                    _log.warning("Not found label model data in database")  
            self.parametes_model = self.save_parameter_before_load_weight()
        except Error as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")

        except Exception as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi không xác định", str(e))

    def _ensure_mode_display_hud_column(self, cursor, conn):
        """Tự động bổ sung cột hud_mode vào bảng mode_display cho các DB cũ (gọi bên trong with _db_lock)."""
        try:
            cursor.execute("SHOW COLUMNS FROM mode_display LIKE 'hud_mode'")
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE mode_display ADD COLUMN hud_mode VARCHAR(255) NOT NULL DEFAULT 'Show HUD' AFTER show_layout"
                )
                if conn is not None and hasattr(conn, 'commit'):
                    conn.commit()
        except Exception as e:
            # Nếu cột đã tồn tại hoặc DB không hỗ trợ SHOW COLUMNS (VD: SQLite mock test) thì bỏ qua an toàn
            if "duplicate column" not in str(e).lower():
                pass

    def save_display_mode(self, cursor, connection, item_code_id, display_mode, layout_mode, show_layout, hud_mode=None):
        from module_3.task_calculator_db import _db_lock
        conn = getattr(connection, 'connection', connection)
        hud_val = str(hud_mode).strip() if hud_mode is not None and str(hud_mode).strip() else "Show HUD"
        with _db_lock:
            self._ensure_mode_display_hud_column(cursor, conn)
            cursor.execute("""
                SELECT id FROM mode_display
                WHERE item_code_id = %s
            """, (item_code_id,))
            result_cursor = cursor.fetchall()
            if result_cursor:
                if hud_mode is None:
                    cursor.execute("""
                        UPDATE mode_display
                        SET display_mode = %s, layout_mode = %s, show_layout = %s
                        WHERE item_code_id = %s
                    """, (display_mode, layout_mode, show_layout, item_code_id))
                else:
                    cursor.execute("""
                        UPDATE mode_display
                        SET display_mode = %s, layout_mode = %s, show_layout = %s, hud_mode = %s
                        WHERE item_code_id = %s
                    """, (display_mode, layout_mode, show_layout, hud_val, item_code_id))
                conn.commit()
            else:
                cursor.execute("""
                    INSERT INTO mode_display (item_code_id, display_mode, layout_mode, show_layout, hud_mode)
                    VALUES (%s, %s, %s, %s, %s)
                """, (item_code_id, display_mode, layout_mode, show_layout, hud_val))
                conn.commit()

    def load_display_mode(self, cursor, connection, item_code_id, ui):
        from module_3.task_calculator_db import _db_lock
        conn = getattr(connection, 'connection', connection)
        with _db_lock:
            self._ensure_mode_display_hud_column(cursor, conn)
            cursor.execute("""
                SELECT display_mode, layout_mode, show_layout, hud_mode FROM mode_display
                WHERE item_code_id = %s
            """, (item_code_id,))
            result_cursor = cursor.fetchone()
        if result_cursor:
            display_mode = result_cursor[0]
            layout_mode = result_cursor[1]
            show_layout = result_cursor[2]
            hud_mode = result_cursor[3] if len(result_cursor) > 3 and result_cursor[3] else "Show HUD"
            ui.comboBox_display_mode.setCurrentText(str(display_mode))
            ui.comboBox_layout_mode_by.setCurrentText(str(layout_mode))
            ui.comboBox_show_ui.setCurrentText(str(show_layout))
            if hasattr(ui, 'comboBox_display_HUD') and ui.comboBox_display_HUD is not None:
                from module_3.hud_renderer import normalize_hud_mode
                ui.comboBox_display_HUD.setCurrentText(normalize_hud_mode(hud_mode))
            

            
class Process_Camera_Device:

    def __init__(self,connection,cursor,uic=None):
        self.uic = uic
        self.connection = connection
        self.cursor = cursor

    def query_camera_type(self, item_code_id, camera):
        self.cursor.execute("""
            SELECT device_type, device_serial, connection_type, ip_address
            FROM NUMS_CAMERA 
            WHERE item_code_id = %s AND nums_camera = %s
        """, (item_code_id, camera))

        row = self.cursor.fetchone()
        if row is None:
            raise ValueError(f"[query_camera_type] Không tìm thấy camera '{camera}' với item_code_id '{item_code_id}'")

        device_type, serial, conn_type, ip_address = row
        return device_type, serial, conn_type, ip_address
    
    def query_mode_id_to_user_index(self,item_code_id,device_ui):
        try:
            camera_name = self.uic.comboBox_camera.currentText()
            mode_name = self.uic.comboBox_mode_auto.currentText()
            index_user_selector = device_ui.comboBox_user_selector.currentIndex()
            user_set_selector = device_ui.comboBox_user_selector.currentText()
            self.cursor.execute("""
                        SELECT id FROM NUMS_CAMERA 
                        WHERE item_code_id = %s AND nums_camera = %s
                    """, (item_code_id, camera_name))
                
            result_camera_id = self.cursor.fetchone() 
            camera_id = result_camera_id[0] if result_camera_id else None
            if camera_id:
                self.cursor.execute("""
                    SELECT id FROM MODE_AUTO 
                    WHERE mode_name = %s AND camera_id = %s 
                """, (mode_name,camera_id))
                mode_row = self.cursor.fetchone()
                mode_id = mode_row[0] if mode_row else None
                if mode_id:
                    self.cursor.execute("""
                    SELECT * FROM USER_SET_CAMERA 
                    WHERE mode_id = %s
                """, (mode_id,))
                    result_record = self.cursor.fetchone() 
                    if not result_record:
                        self.cursor.execute("""
                            INSERT INTO USER_SET_CAMERA (index_user_selector, user_set_selector,mode_id)
                            VALUES (%s, %s, %s)
                        """, (index_user_selector,user_set_selector,mode_id))
                        
                    else:
                        self.cursor.execute("""
                            UPDATE USER_SET_CAMERA 
                            SET index_user_selector = %s, user_set_selector = %s
                            WHERE mode_id = %s
                        """, (index_user_selector,user_set_selector,mode_id))

                    self.connection.connection.commit()
                    if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                        self.uic.config_logger.set_status('userset_camera', 'success', f"Đã lưu UserSet '{user_set_selector}' cho mode '{mode_name}'")
                    QMessageBox.information(None, "Information", f"Lưu thay đổi thành công")
                else:
                    if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                        self.uic.config_logger.set_status('userset_camera', 'error', f"Chưa tồn tại Mode '{mode_name}' trong CSDL để gán UserSet")
                    QMessageBox.critical(None, "Error", f"Mode '{mode_name}' chưa tồn tại!")
            else:
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('userset_camera', 'error', f"Không tìm thấy camera '{camera_name}'")
                QMessageBox.critical(None, "Error", f"Không tìm thấy camera '{camera_name}'!")
        except Exception as error:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('userset_camera', 'error', f"Lỗi lưu UserSet: {str(error)}")
            QMessageBox.critical(None, "Error", f"Lỗi Insert: {str(error)}")


        
    