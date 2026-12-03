# -*- coding: utf-8 -*-
"""
Module: edit_line_dialog.py
Mục đích: Hộp thoại (UI) chỉnh sửa toàn diện tất cả các thông số cấu hình của 1 dòng (nhãn)
trong bảng Model Parameters mà không cần phải cuộn ngang bảng.
Font chữ: Segoe UI 10pt, thiết kế hiện đại, chuyên nghiệp.
"""

import re
from typing import Dict, Any, Optional
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QLineEdit, QCheckBox, QSpinBox, QSlider, QPushButton,
    QGroupBox, QFrame, QMessageBox, QScrollArea, QWidget
)
from module_1.root_path import resource_path


class EditLineDialog(QDialog):
    """
    Hộp thoại chỉnh sửa thông số cấu hình của một dòng (nhãn).
    """

    def __init__(
        self,
        row_data: Dict[str, Any],
        model_column: list,
        camera_name: str = "",
        model_name: str = "",
        row_index: int = 0,
        is_editable: bool = True,
        parent: Optional[QWidget] = None
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.row_data = dict(row_data or {})
        self.model_column = list(model_column or [])
        self.camera_name = str(camera_name)
        self.model_name = str(model_name)
        self.row_index = row_index
        self.is_editable = is_editable
        self.result_values: Dict[str, Any] = {}

        if self.is_editable:
            self.setWindowTitle("Chỉnh Sửa Thông Số Dòng (Edit Line Parameters)")
        else:
            self.setWindowTitle("Xem Thông Số Dòng (View Line Parameters) - [Chỉ Xem]")

        self.setMinimumWidth(640)
        self.setMinimumHeight(680)
        self.resize(800, 720)

        # Áp dụng font Segoe UI 10pt toàn bộ dialog
        app_font = QtGui.QFont("Segoe UI", 10)
        self.setFont(app_font)

        self._apply_stylesheet()
        self._build_ui()
        self._load_values()

        if not self.is_editable:
            self._set_read_only_mode()

    def _apply_stylesheet(self):
        icon_check_path = resource_path("module_3/assert/icon/check_white.png").replace("\\", "/")
        self.setStyleSheet(f"""
            QDialog {{
                background-color: #f8fafc;
                color: #0f172a;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
            }}
            QScrollArea {{
                background-color: transparent;
                border: none;
            }}
            QScrollBar:vertical {{
                border: none;
                background: #f1f5f9;
                width: 8px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical {{
                background: #cbd5e1;
                min-height: 24px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: #94a3b8;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QGroupBox {{
                background-color: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 8px;
                margin-top: 14px;
                padding-top: 16px;
                padding-bottom: 12px;
                padding-left: 12px;
                padding-right: 12px;
                font-weight: bold;
                font-size: 10pt;
                color: #0f172a;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 12px;
                padding: 0 8px;
                background-color: #ffffff;
                color: #0f172a;
                font-weight: bold;
            }}
            QLabel {{
                color: #334155;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
                font-weight: 500;
            }}
            QLineEdit, QSpinBox {{
                background-color: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 6px 10px;
                color: #0f172a;
                font-size: 10pt;
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }}
            QLineEdit:focus, QSpinBox:focus {{
                border: 1.5px solid #2563eb;
                background-color: #f8fafc;
            }}
            QLineEdit:read-only, QSpinBox:disabled {{
                background-color: #f1f5f9;
                color: #64748b;
                border: 1px solid #e2e8f0;
            }}
            QCheckBox {{
                color: #1e293b;
                font-size: 10pt;
                spacing: 8px;
                font-weight: 500;
            }}
            QCheckBox::indicator {{
                width: 19px;
                height: 19px;
                border: 1.5px solid #cbd5e1;
                border-radius: 4px;
                background-color: #ffffff;
            }}
            QCheckBox::indicator:hover {{
                border-color: #0284c7;
                background-color: #f8fafc;
            }}
            QCheckBox::indicator:checked {{
                background-color: #0284c7;
                border: 1.5px solid #0284c7;
                image: url("{icon_check_path}");
            }}
            QCheckBox#chkEnable::indicator:hover {{
                border-color: #059669;
                background-color: #ecfdf5;
            }}
            QCheckBox#chkEnable::indicator:checked {{
                background-color: #059669;
                border: 1.5px solid #059669;
                image: url("{icon_check_path}");
            }}
            QCheckBox#chkOK::indicator:hover {{
                border-color: #0284c7;
                background-color: #f0f9ff;
            }}
            QCheckBox#chkOK::indicator:checked {{
                background-color: #0284c7;
                border: 1.5px solid #0284c7;
                image: url("{icon_check_path}");
            }}
            QCheckBox#chkNG::indicator:hover {{
                border-color: #dc2626;
                background-color: #fef2f2;
            }}
            QCheckBox#chkNG::indicator:checked {{
                background-color: #dc2626;
                border: 1.5px solid #dc2626;
                image: url("{icon_check_path}");
            }}
            QSlider::groove:horizontal {{
                border: none;
                height: 6px;
                background: #e2e8f0;
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: #0284c7;
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: #ffffff;
                border: 2px solid #0284c7;
                width: 16px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 8px;
            }}
            QSlider::handle:horizontal:hover {{
                background: #0284c7;
                border: 2px solid #ffffff;
            }}
            QPushButton#btnConfirm {{
                background-color: #0284c7;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 8px 24px;
                font-weight: bold;
                font-size: 10pt;
            }}
            QPushButton#btnConfirm:hover {{
                background-color: #0369a1;
            }}
            QPushButton#btnConfirm:pressed {{
                background-color: #075985;
            }}
            QPushButton#btnCancel {{
                background-color: #f1f5f9;
                color: #475569;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 8px 20px;
                font-weight: 600;
                font-size: 10pt;
            }}
            QPushButton#btnCancel:hover {{
                background-color: #e2e8f0;
                color: #0f172a;
                border-color: #94a3b8;
            }}
            QPushButton#btnCancel:pressed {{
                background-color: #cbd5e1;
            }}
            QPushButton#btnPreset {{
                background-color: #f1f5f9;
                color: #1e293b;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 9pt;
                font-weight: 600;
            }}
            QPushButton#btnPreset:hover {{
                background-color: #e2e8f0;
                color: #0f172a;
                border-color: #94a3b8;
            }}
        """)

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(18, 16, 18, 16)
        main_layout.setSpacing(12)

        # Header bar
        header_frame = QFrame(self)
        header_frame.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 8px;
                padding: 6px 12px;
            }
        """)
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(10, 6, 10, 6)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        title_lbl = QLabel("✏️ CHỈNH SỬA THÔNG SỐ DÒNG (EDIT PARAMETERS)")
        title_lbl.setStyleSheet("font-size: 12pt; font-weight: bold; color: #0f172a;")
        title_col.addWidget(title_lbl)

        sub_info = f"Dòng: {self.row_index + 1}"
        if self.camera_name:
            sub_info += f" | Camera: {self.camera_name}"
        if self.model_name:
            sub_info += f" | Model: {self.model_name}"

        sub_lbl = QLabel(sub_info)
        sub_lbl.setStyleSheet("font-size: 9.5pt; color: #64748b; font-weight: 500;")
        title_col.addWidget(sub_lbl)

        header_layout.addLayout(title_col)
        header_layout.addStretch()

        if self.camera_name or self.model_name:
            scope_badge = QLabel(f"Camera: {self.camera_name or 'N/A'} | Model: {self.model_name or 'N/A'}")
            scope_badge.setStyleSheet("""
                background-color: #e0f2fe;
                color: #0369a1;
                font-weight: bold;
                padding: 5px 12px;
                border-radius: 6px;
                font-size: 10pt;
                border: 1px solid #bae6fd;
            """)
            header_layout.addWidget(scope_badge)

        self.lbl_badge = QLabel("")
        self.lbl_badge.setStyleSheet("""
            background-color: #ecfdf5;
            color: #047857;
            border: 1px solid #a7f3d0;
            border-radius: 6px;
            padding: 5px 14px;
            font-weight: bold;
            font-size: 10pt;
        """)
        header_layout.addWidget(self.lbl_badge)
        main_layout.addWidget(header_frame)

        # Scrollable Content Area
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(4, 4, 4, 4)
        content_layout.setSpacing(14)

        # -------------------------------------------------------------
        # Group 1: Nhãn & Phán Định Logic (Label & Judgment)
        # -------------------------------------------------------------
        grp_basic = QGroupBox("🏷️ Thông Tin Nhãn & Phán Định (Label & Judgment)", content_widget)
        basic_layout = QGridLayout(grp_basic)
        basic_layout.setVerticalSpacing(10)
        basic_layout.setHorizontalSpacing(16)

        # Label Name
        basic_layout.addWidget(QLabel("Tên nhãn (Label Name):"), 0, 0)
        self.txt_label_name = QLineEdit()
        self.txt_label_name.setPlaceholderText("Tên nhãn phát hiện...")
        self.txt_label_name.textChanged.connect(self._on_label_name_changed)
        basic_layout.addWidget(self.txt_label_name, 0, 1, 1, 3)

        # Checkboxes: Enable, OK, NG (với dấu tích V sắc nét và màu sắc trực quan)
        self.chk_enable = QCheckBox("Kích hoạt kiểm tra (Enable)")
        self.chk_enable.setObjectName("chkEnable")
        self.chk_enable.setStyleSheet("color: #047857; font-weight: bold;")
        self.chk_enable.setCursor(Qt.PointingHandCursor)

        self.chk_ok = QCheckBox("Đánh giá OK ✔")
        self.chk_ok.setObjectName("chkOK")
        self.chk_ok.setStyleSheet("color: #0284c7; font-weight: bold;")
        self.chk_ok.setCursor(Qt.PointingHandCursor)

        self.chk_ng = QCheckBox("Đánh giá NG ✘")
        self.chk_ng.setObjectName("chkNG")
        self.chk_ng.setStyleSheet("color: #b91c1c; font-weight: bold;")
        self.chk_ng.setCursor(Qt.PointingHandCursor)

        basic_layout.addWidget(self.chk_enable, 1, 0, 1, 2)
        basic_layout.addWidget(self.chk_ok, 1, 2)
        basic_layout.addWidget(self.chk_ng, 1, 3)

        # Quantity (Qty)
        basic_layout.addWidget(QLabel("Số lượng yêu cầu (Qty):"), 2, 0)
        self.spin_qty = QSpinBox()
        self.spin_qty.setRange(0, 99999)
        self.spin_qty.setValue(1)
        basic_layout.addWidget(self.spin_qty, 2, 1)

        content_layout.addWidget(grp_basic)

        # -------------------------------------------------------------
        # Group 2: Độ Tin Cậy (Confidence Threshold)
        # -------------------------------------------------------------
        grp_conf = QGroupBox("🎯 Ngưỡng Độ Tin Cậy (Confidence Threshold)", content_widget)
        conf_layout = QVBoxLayout(grp_conf)
        conf_layout.setSpacing(8)

        conf_top_row = QHBoxLayout()
        conf_top_row.addWidget(QLabel("Ngưỡng tin cậy (0 - 100%):"))
        conf_top_row.addStretch()

        self.spin_conf = QSpinBox()
        self.spin_conf.setRange(0, 100)
        self.spin_conf.setSuffix(" %")
        self.spin_conf.setFixedWidth(80)
        self.spin_conf.setAlignment(Qt.AlignCenter)
        conf_top_row.addWidget(self.spin_conf)
        conf_layout.addLayout(conf_top_row)

        self.slider_conf = QSlider(Qt.Horizontal)
        self.slider_conf.setRange(0, 100)
        self.slider_conf.setSingleStep(1)
        conf_layout.addWidget(self.slider_conf)

        # Connect Slider <-> SpinBox
        self.slider_conf.valueChanged.connect(self.spin_conf.setValue)
        self.spin_conf.valueChanged.connect(self.slider_conf.setValue)

        # Preset buttons
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Chọn nhanh: "))
        for val in [25, 40, 50, 60, 70, 80, 90]:
            btn = QPushButton(f"{val}%")
            btn.setObjectName("btnPreset")
            btn.clicked.connect(lambda _=False, v=val: self.spin_conf.setValue(v))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        conf_layout.addLayout(preset_row)

        content_layout.addWidget(grp_conf)

        # -------------------------------------------------------------
        # Group 3: Ngưỡng Kích Thước Bounding Box (Dimensions)
        # -------------------------------------------------------------
        grp_size = QGroupBox("📐 Giới Hạn Kích Thước Bounding Box (Pixels)", content_widget)
        size_layout = QGridLayout(grp_size)
        size_layout.setVerticalSpacing(10)
        size_layout.setHorizontalSpacing(16)

        # Width
        size_layout.addWidget(QLabel("Min Width (px):"), 0, 0)
        self.spin_min_width = QSpinBox()
        self.spin_min_width.setRange(0, 99999)
        self.spin_min_width.setValue(1)
        size_layout.addWidget(self.spin_min_width, 0, 1)

        size_layout.addWidget(QLabel("Max Width (px):"), 0, 2)
        self.spin_max_width = QSpinBox()
        self.spin_max_width.setRange(0, 99999)
        self.spin_max_width.setValue(10000)
        size_layout.addWidget(self.spin_max_width, 0, 3)

        # Height
        size_layout.addWidget(QLabel("Min Height (px):"), 1, 0)
        self.spin_min_height = QSpinBox()
        self.spin_min_height.setRange(0, 99999)
        self.spin_min_height.setValue(1)
        size_layout.addWidget(self.spin_min_height, 1, 1)

        size_layout.addWidget(QLabel("Max Height (px):"), 1, 2)
        self.spin_max_height = QSpinBox()
        self.spin_max_height.setRange(0, 99999)
        self.spin_max_height.setValue(10000)
        size_layout.addWidget(self.spin_max_height, 1, 3)

        content_layout.addWidget(grp_size)

        # -------------------------------------------------------------
        # Group 4: Giao Tiếp PLC & Thanh Ghi (PLC Signals)
        # -------------------------------------------------------------
        grp_plc = QGroupBox("⚡ Tín Hiệu PLC & Thanh Ghi (PLC Registers & Values)", content_widget)
        plc_layout = QGridLayout(grp_plc)
        plc_layout.setVerticalSpacing(10)
        plc_layout.setHorizontalSpacing(16)

        plc_layout.addWidget(QLabel("Thanh ghi PLC (Register):"), 0, 0)
        self.txt_register = QLineEdit()
        self.txt_register.setPlaceholderText("VD: DM1000, MR50, R20, T0, C1...")
        self.txt_register.textChanged.connect(self._on_register_text_changed)
        plc_layout.addWidget(self.txt_register, 0, 1)

        plc_layout.addWidget(QLabel("Value State:"), 0, 2)
        self.txt_val_state = QLineEdit()
        self.txt_val_state.setPlaceholderText("Số nguyên (VD: 1)...")
        plc_layout.addWidget(self.txt_val_state, 0, 3)

        plc_layout.addWidget(QLabel("Value OK:"), 1, 0)
        self.txt_val_ok = QLineEdit()
        self.txt_val_ok.setPlaceholderText("Số nguyên (VD: 1)...")
        plc_layout.addWidget(self.txt_val_ok, 1, 1)

        plc_layout.addWidget(QLabel("Value NG:"), 1, 2)
        self.txt_val_ng = QLineEdit()
        self.txt_val_ng.setPlaceholderText("Số nguyên (VD: 2)...")
        plc_layout.addWidget(self.txt_val_ng, 1, 3)

        content_layout.addWidget(grp_plc)
        content_layout.addStretch()

        scroll_area.setWidget(content_widget)
        main_layout.addWidget(scroll_area)

        # -------------------------------------------------------------
        # Action Buttons (Cancel & Confirm)
        # -------------------------------------------------------------
        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 8, 0, 0)

        lbl_guide = QLabel("💡 Gợi ý: Thay đổi thông số sẽ cập nhật trực tiếp vào \nbảng Model Parameters khi nhấn Xác Nhận.")
        lbl_guide.setStyleSheet("color: #64748b; font-size: 9.5pt;")
        btn_layout.addWidget(lbl_guide)

        btn_layout.addStretch()

        self.btn_cancel = QPushButton("Hủy Bỏ (Cancel)")
        self.btn_cancel.setObjectName("btnCancel")
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_confirm = QPushButton("💾 Xác Nhận Cập Nhật (Confirm)")
        self.btn_confirm.setObjectName("btnConfirm")
        self.btn_confirm.clicked.connect(self._on_confirm_clicked)
        btn_layout.addWidget(self.btn_confirm)

        main_layout.addLayout(btn_layout)

    def _on_label_name_changed(self, text: str):
        lbl = text.strip() or "N/A"
        self.lbl_badge.setText(f"🏷️ {lbl}")

    def _on_register_text_changed(self, text: str):
        # Tự động viết hoa không ép tiền tố
        if text and text != text.upper():
            cursor_pos = self.txt_register.cursorPosition()
            self.txt_register.blockSignals(True)
            self.txt_register.setText(text.upper())
            self.txt_register.setCursorPosition(cursor_pos)
            self.txt_register.blockSignals(False)

    def _load_values(self):
        """Nạp dữ liệu từ row_data vào các widget điều khiển."""
        data = self.row_data

        # 1. Label Name
        lbl_name = str(data.get("Label Name", "")).strip()
        self.txt_label_name.setText(lbl_name)
        self._on_label_name_changed(lbl_name)

        # 2. Checkboxes
        self.chk_enable.setChecked(bool(data.get("Enable", True)))
        self.chk_ok.setChecked(bool(data.get("OK ✔", False)))
        self.chk_ng.setChecked(bool(data.get("NG ✘", False)))

        # 3. Quantity
        qty_str = str(data.get("Qty", "1")).strip()
        self.spin_qty.setValue(int(qty_str) if qty_str.isdigit() else 1)

        # 4. Confidence
        conf_str = str(data.get("Confidence", "50")).strip()
        conf_val = int(conf_str) if conf_str.isdigit() else 50
        self.spin_conf.setValue(max(0, min(100, conf_val)))

        # 5. Dimensions
        min_w = str(data.get("Min Width", "1")).strip()
        self.spin_min_width.setValue(int(min_w) if min_w.isdigit() else 1)

        max_w = str(data.get("Max Width", "10000")).strip()
        self.spin_max_width.setValue(int(max_w) if max_w.isdigit() else 10000)

        min_h = str(data.get("Min Height", "1")).strip()
        self.spin_min_height.setValue(int(min_h) if min_h.isdigit() else 1)

        max_h = str(data.get("Max Height", "10000")).strip()
        self.spin_max_height.setValue(int(max_h) if max_h.isdigit() else 10000)

        # 6. PLC Registers & Values
        reg_val = str(data.get("Register", "")).strip()
        self.txt_register.setText(reg_val)

        val_state = str(data.get("Value State", "")).strip()
        if val_state.lower() in ('none', 'null', 'no value'):
            val_state = ""
        self.txt_val_state.setText(val_state)

        val_ok = str(data.get("Value OK", "")).strip()
        if val_ok.lower() in ('none', 'null', 'no value'):
            val_ok = ""
        self.txt_val_ok.setText(val_ok)

        val_ng = str(data.get("Value NG", "")).strip()
        if val_ng.lower() in ('none', 'null', 'no value'):
            val_ng = ""
        self.txt_val_ng.setText(val_ng)

    def _set_read_only_mode(self):
        """Khóa các điều khiển khi bảng đang ở chế độ chỉ đọc."""
        self.txt_label_name.setReadOnly(True)
        self.chk_enable.setEnabled(False)
        self.chk_ok.setEnabled(False)
        self.chk_ng.setEnabled(False)
        self.spin_qty.setEnabled(False)
        self.spin_conf.setEnabled(False)
        self.slider_conf.setEnabled(False)
        self.spin_min_width.setEnabled(False)
        self.spin_max_width.setEnabled(False)
        self.spin_min_height.setEnabled(False)
        self.spin_max_height.setEnabled(False)
        self.txt_register.setReadOnly(True)
        self.txt_val_state.setReadOnly(True)
        self.txt_val_ok.setReadOnly(True)
        self.txt_val_ng.setReadOnly(True)
        self.btn_confirm.setEnabled(False)
        self.btn_confirm.setVisible(False)
        self.btn_cancel.setText("Đóng (Close)")
        self.lbl_badge.setText(self.lbl_badge.text() + " [Chỉ Xem]")
        self.lbl_badge.setStyleSheet("""
            background-color: #fee2e2;
            color: #b91c1c;
            border: 1px solid #fca5a5;
            border-radius: 6px;
            padding: 5px 14px;
            font-weight: bold;
            font-size: 10pt;
        """)

    def _on_confirm_clicked(self):
        """Xác thực dữ liệu trước khi hoàn tất lưu."""
        lbl_name = self.txt_label_name.text().strip()
        if not lbl_name:
            QMessageBox.warning(self, "Thiếu Thông Tin", "Tên nhãn (Label Name) không được để trống!")
            self.txt_label_name.setFocus()
            return

        # Kiểm tra tính hợp lệ của thanh ghi PLC nếu có nhập hoặc nếu đang Enable
        reg_str = self.txt_register.text().strip().upper()
        is_enabled = self.chk_enable.isChecked()

        if is_enabled or reg_str:
            if reg_str:
                match = re.match(r'^(DM|MR|R|T|C)\s*(\d+(\.\d+)?)$', reg_str)
                if not match:
                    QMessageBox.warning(
                        self,
                        "Lỗi Nhập Liệu",
                        f"Giá trị thanh ghi '{reg_str}' không hợp lệ!\n\n"
                        f"Thanh ghi PLC bắt buộc phải bắt đầu bằng một trong các tiền tố: DM, MR, R, T, C kèm số.\n"
                        f"(Ví dụ hợp lệ: DM1000, MR50, R20, T0, C1)"
                    )
                    self.txt_register.setFocus()
                    return
                reg_str = f"{match.group(1)}{match.group(2)}"

        # Kiểm tra các ô giá trị PLC phải là số nguyên nếu có nhập
        for name, txt_widget in [
            ("Value State", self.txt_val_state),
            ("Value OK", self.txt_val_ok),
            ("Value NG", self.txt_val_ng)
        ]:
            val_txt = txt_widget.text().strip()
            if val_txt:
                if not re.match(r'^-?\d+$', val_txt):
                    QMessageBox.warning(
                        self,
                        "Lỗi Nhập Liệu",
                        f"Trường '{name}' có giá trị '{val_txt}' không hợp lệ!\nGiá trị phải là số nguyên (không chứa chữ hoặc dấu chấm)."
                    )
                    txt_widget.setFocus()
                    return

        # Kiểm tra logic kích thước Bounding Box
        min_w = self.spin_min_width.value()
        max_w = self.spin_max_width.value()
        if max_w > 0 and min_w > max_w:
            QMessageBox.warning(
                self,
                "Lỗi Kích Thước",
                f"Min Width ({min_w}) không được lớn hơn Max Width ({max_w})!"
            )
            self.spin_min_width.setFocus()
            return

        min_h = self.spin_min_height.value()
        max_h = self.spin_max_height.value()
        if max_h > 0 and min_h > max_h:
            QMessageBox.warning(
                self,
                "Lỗi Kích Thước",
                f"Min Height ({min_h}) không được lớn hơn Max Height ({max_h})!"
            )
            self.spin_min_height.setFocus()
            return

        # Tổng hợp dữ liệu kết quả theo chuẩn các cột của model
        self.result_values = {
            "Label Name": lbl_name,
            "Enable": self.chk_enable.isChecked(),
            "OK ✔": self.chk_ok.isChecked(),
            "NG ✘": self.chk_ng.isChecked(),
            "Qty": str(self.spin_qty.value()),
            "Confidence": str(self.spin_conf.value()),
            "Min Width": str(min_w),
            "Max Width": str(max_w),
            "Min Height": str(min_h),
            "Max Height": str(max_h),
            "Register": reg_str,
            "Value State": self.txt_val_state.text().strip(),
            "Value OK": self.txt_val_ok.text().strip(),
            "Value NG": self.txt_val_ng.text().strip(),
        }

        self.accept()

    def get_updated_values(self) -> Dict[str, Any]:
        """Trả về dữ liệu đã được chỉnh sửa và xác thực."""
        return dict(self.result_values)
