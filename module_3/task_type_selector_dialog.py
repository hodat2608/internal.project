# -*- coding: utf-8 -*-
"""
Module: task_type_selector_dialog.py
Mục đích: Hộp thoại lựa chọn loại tác vụ kiểm tra khi người dùng nhấn "Thêm Task Mới" (5 Cards):
  Nhóm Bounding Box (3 Cards):
    1. Task Rule Calculator (RELATION_COORDINATE)
    2. ROI Zone Inspector (ROI_ZONE_INSPECTION)
    3. Cross-Shot Aggregation (MULTI_SHOT_AGGREGATION)
  Nhóm Chuyên Biệt OBB & Segmentation (2 Cards):
    4. OBB Inspector Studio (OBB_INSPECTION — Rotation Box / Oriented Bounding Box)
    5. Segmentation Inspector Studio (SEG_INSPECTION — Instance Segmentation)

Hiển thị trực quan theo đúng Task Type của Model hiện tại:
  - Các Card tương thích: bật sáng & cho phép chọn.
  - Các Card KHÔNG tương thích: đóng khung đỏ (#dc2626), gắn nhãn khóa 🔒 và vô hiệu hóa (disabled).
"""

from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt

from module_3.yolo_factory import YoloFactory


class TaskTypeCard(QtWidgets.QFrame):
    """Card hiển thị lựa chọn loại tác vụ — hỗ trợ trạng thái tương thích (mở) hoặc khóa khung đỏ (disabled)."""
    clicked = QtCore.pyqtSignal(str)

    def __init__(
        self,
        task_type: str,
        icon_str: str,
        title: str,
        tag: str,
        tag_color: str,
        desc_lines: list,
        scope_badge: str = "",
        is_compatible: bool = True,
        lock_reason: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.task_type = task_type
        self.is_compatible = bool(is_compatible)
        self.setObjectName(f"card_{task_type}")
        self.setCursor(Qt.PointingHandCursor if self.is_compatible else Qt.ForbiddenCursor)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        # Compatibility status badge bar (top)
        status_lbl = QtWidgets.QLabel()
        status_lbl.setFont(QtGui.QFont("Segoe UI", 8, QtGui.QFont.Bold))
        if self.is_compatible:
            status_lbl.setText(f"✅ KHẢ DỤNG • {scope_badge}" if scope_badge else "✅ KHẢ DỤNG CHO MODEL NÀY")
            status_lbl.setStyleSheet(
                "background-color: #dcfce7; color: #166534; border: 1px solid #86efac; "
                "border-radius: 4px; padding: 3px 8px;"
            )
        else:
            reason_txt = lock_reason or f"Chỉ dành cho {scope_badge}"
            status_lbl.setText(f"🔒 KHÓA • {reason_txt}")
            status_lbl.setStyleSheet(
                "background-color: #fee2e2; color: #b91c1c; border: 1px solid #f87171; "
                "border-radius: 4px; padding: 3px 8px;"
            )
        layout.addWidget(status_lbl)

        # Header: Icon + Title + Tag
        header_layout = QtWidgets.QHBoxLayout()
        header_layout.setSpacing(8)

        lbl_icon = QtWidgets.QLabel(icon_str)
        lbl_icon.setStyleSheet("font-size: 26px; border: none; background: transparent;")
        header_layout.addWidget(lbl_icon)

        title_col = QtWidgets.QVBoxLayout()
        title_col.setSpacing(2)

        lbl_title = QtWidgets.QLabel(title)
        title_color = "#0f172a" if self.is_compatible else "#7f1d1d"
        lbl_title.setStyleSheet(
            f"font-family: 'Segoe UI'; font-size: 10.5pt; font-weight: bold; "
            f"color: {title_color}; border: none; background: transparent;"
        )
        title_col.addWidget(lbl_title)

        lbl_tag = QtWidgets.QLabel(tag)
        tag_fg = tag_color if self.is_compatible else "#991b1b"
        tag_bg = "#f1f5f9" if self.is_compatible else "#fee2e2"
        lbl_tag.setStyleSheet(
            f"font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; color: {tag_fg}; "
            f"background: {tag_bg}; padding: 2px 6px; border-radius: 4px; border: none;"
        )
        lbl_tag.setFixedHeight(20)
        title_col.addWidget(lbl_tag)

        header_layout.addLayout(title_col)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        # Description list
        desc_color = "#334155" if self.is_compatible else "#991b1b"
        for line in desc_lines:
            lbl_desc = QtWidgets.QLabel(f"• {line}")
            lbl_desc.setWordWrap(True)
            lbl_desc.setStyleSheet(
                f"font-family: 'Segoe UI'; font-size: 9.2pt; color: {desc_color}; "
                f"border: none; background: transparent;"
            )
            layout.addWidget(lbl_desc)

        layout.addStretch()

        # Action Button
        if self.is_compatible:
            btn_select = QtWidgets.QPushButton(f"Chọn {title} →")
            btn_select.setCursor(Qt.PointingHandCursor)
            btn_select.setStyleSheet(f"""
                QPushButton {{
                    background-color: #077500;
                    color: #FFFFFF;
                    font-family: 'Segoe UI';
                    font-weight: 600;
                    font-size: 9.5pt;
                    border: none;
                    border-radius: 6px;
                    padding: 7px 12px;
                }}
                QPushButton:hover {{
                    background-color: {tag_color};
                    color: #ffffff;
                }}
            """)
            btn_select.clicked.connect(lambda: self.clicked.emit(self.task_type))
        else:
            btn_select = QtWidgets.QPushButton("🔒 Không khả dụng với Task Type hiện tại")
            btn_select.setEnabled(False)
            btn_select.setStyleSheet("""
                QPushButton {
                    background-color: #fecaca;
                    color: #991b1b;
                    font-family: 'Segoe UI';
                    font-weight: 600;
                    font-size: 9pt;
                    border: 1px solid #f87171;
                    border-radius: 6px;
                    padding: 7px 10px;
                }
            """)
        layout.addWidget(btn_select)

        # Card Border & Background Styling
        if self.is_compatible:
            self.setStyleSheet(f"""
                QFrame#card_{task_type} {{
                    background-color: #ffffff;
                    border: 2px solid #059669;
                    border-radius: 12px;
                }}
                QFrame#card_{task_type}:hover {{
                    background-color: #ecfdf5;
                    border: 2px solid {tag_color};
                }}
            """)
        else:
            # Đóng khung đỏ nổi bật + vô hiệu hóa hoàn toàn cho các card không khớp Task Type của Model
            self.setStyleSheet(f"""
                QFrame#card_{task_type} {{
                    background-color: #fef2f2;
                    border: 2px solid #dc2626;
                    border-radius: 12px;
                }}
            """)

    def mousePressEvent(self, event):
        if self.is_compatible and event.button() == Qt.LeftButton:
            self.clicked.emit(self.task_type)
        super().mousePressEvent(event)


class TaskTypeSelectorDialog(QtWidgets.QDialog):
    """
    Hộp thoại chọn loại Task mới gồm 5 Card (3 Card Bounding Box + 2 Card OBB & Segmentation),
    tự động khóa khung đỏ các Card không thuộc Task Type của Model hiện tại.
    """

    def __init__(self, parent=None, model_task_type: str = YoloFactory.TASK_BBOX):
        super().__init__(parent)
        self.model_task_type = YoloFactory.normalize_task(model_task_type or YoloFactory.TASK_BBOX)
        valid_tasks = (
            YoloFactory.TASK_BBOX,
            YoloFactory.TASK_ROTATION,
            YoloFactory.TASK_SEG,
            YoloFactory.TASK_POSE,
            YoloFactory.TASK_CLASSIFY,
        )
        if self.model_task_type not in valid_tasks:
            self.model_task_type = YoloFactory.TASK_BBOX

        self.setWindowTitle(f"Chọn Loại Tác Vụ Mới (5 Task Cards) — Model: {self.model_task_type}")
        self.setFont(QtGui.QFont("Segoe UI", 10))
        self.resize(1160, 850)
        self.setMinimumSize(1020, 660)
        self.setModal(True)
        self.selected_type = 'RELATION_COORDINATE'

        self.setStyleSheet("""
            QDialog {
                background-color: #f1f5f9;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
            }
            QLabel, QPushButton {
                font-family: 'Segoe UI', Arial, sans-serif;
            }
        """)

        self._init_ui()

    def _init_ui(self):
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # Header + Active Model Task Type Banner
        header_row = QtWidgets.QHBoxLayout()
        title_col = QtWidgets.QVBoxLayout()
        title_col.setSpacing(2)
        lbl_main = QtWidgets.QLabel("CHỌN LOẠI TÁC VỤ KIỂM TRA (TASK WORKSPACE — 5 CARDS)")
        lbl_main.setStyleSheet("font-size: 13pt; font-weight: bold; color: #0f172a;")
        title_col.addWidget(lbl_main)

        lbl_sub = QtWidgets.QLabel(
            "Các Card khung xanh là khả dụng cho chế độ Model hiện tại; các Card khung đỏ bị khóa để tránh cấu hình nhầm loại Task."
        )
        lbl_sub.setStyleSheet("font-size: 9.5pt; color: #475569;")
        title_col.addWidget(lbl_sub)
        header_row.addLayout(title_col)
        header_row.addStretch()

        badge_colors = {
            YoloFactory.TASK_BBOX: ("#dbeafe", "#1d4ed8", "#93c5fd", "📦 Horizontal Bounding Box (HBB)"),
            YoloFactory.TASK_ROTATION: ("#ccfbf1", "#0f766e", "#5eead4", "🧭 Oriented Bounding Box (OBB)"),
            YoloFactory.TASK_SEG: ("#fae8ff", "#86198f", "#e879f9", "🎨 Instance Segmentation"),
            YoloFactory.TASK_POSE: ("#fef3c7", "#92400e", "#fcd34d", "🦴 Pose Estimation"),
            YoloFactory.TASK_CLASSIFY: ("#e0e7ff", "#3730a3", "#a5b4fc", "🏷️ Image Classification"),
        }
        bg, fg, bd, btxt = badge_colors.get(self.model_task_type, badge_colors[YoloFactory.TASK_BBOX])
        lbl_mode = QtWidgets.QLabel(f"Model hiện tại: {btxt}")
        lbl_mode.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1.5px solid {bd}; "
            f"border-radius: 8px; padding: 6px 14px; font-weight: 700; font-size: 10pt;"
        )
        header_row.addWidget(lbl_mode)
        main_layout.addLayout(header_row)

        is_bbox = (self.model_task_type == YoloFactory.TASK_BBOX)
        is_obb = (self.model_task_type == YoloFactory.TASK_ROTATION)
        is_seg = (self.model_task_type == YoloFactory.TASK_SEG)

        # ---- ROW 1: 3 CARDS HORIZONTAL BOUNDING BOX (HBB) ----
        lbl_row1 = QtWidgets.QLabel("📦 NHÓM 1: TÁC VỤ CHO HORIZONTAL BOUNDING BOX — HBB (3 Cards)")
        lbl_row1.setStyleSheet("font-size: 10pt; font-weight: 700; color: #1e40af; padding-top: 2px;")
        main_layout.addWidget(lbl_row1)

        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(14)

        card_calc = TaskTypeCard(
            task_type='RELATION_COORDINATE',
            icon_str="📐",
            title="Task Rule Calculator",
            tag="Horizontal Bounding Box (HBB) / Hình Học & Tọa Độ",
            tag_color="#2563eb",
            desc_lines=[
                "Kiểm tra kích thước, khoảng cách tâm, khoảng cách mép giữa các nhãn.",
                "Toán tử so sánh: >, <, ==, BETWEEN, INSIDE, OVERLAP, DIST_X/Y.",
                "Phán định độc lập trên từng khung Model Horizontal Bounding Box (HBB).",
            ],
            scope_badge="Horizontal Bounding Box (HBB)",
            is_compatible=is_bbox,
            lock_reason="Chỉ dành cho Horizontal Bounding Box (HBB)",
            parent=self,
        )
        card_calc.clicked.connect(self._on_type_selected)
        row1.addWidget(card_calc, 1)

        card_roi = TaskTypeCard(
            task_type='ROI_ZONE_INSPECTION',
            icon_str="🖼️",
            title="ROI Zone Inspector",
            tag="Horizontal Bounding Box (HBB) / Multi-Zone ROI & Mask",
            tag_color="#0284c7",
            desc_lines=[
                "Khoanh vùng đa vùng đối tượng (Inspection / Mask Trong-Ngoài / Presence / Highlight).",
                "Hỗ trợ ROI bám nhãn Anchor theo Tâm, BBox và khoảng cách Offset.",
                "Độc lập theo từng góc chụp Model Horizontal Bounding Box (HBB).",
            ],
            scope_badge="Horizontal Bounding Box (HBB)",
            is_compatible=is_bbox,
            lock_reason="Chỉ dành cho Horizontal Bounding Box (HBB)",
            parent=self,
        )
        card_roi.clicked.connect(self._on_type_selected)
        row1.addWidget(card_roi, 1)

        card_multishot = TaskTypeCard(
            task_type='MULTI_SHOT_AGGREGATION',
            icon_str="🔄",
            title="Cross-Shot Aggregation",
            tag="Horizontal Bounding Box (HBB) / Chu Kỳ Liên Model",
            tag_color="#7c3aed",
            desc_lines=[
                "Tổng hợp phế phẩm liên ảnh trong chu kỳ đa shot của Camera.",
                "Phán định theo ngưỡng tổng shot NG, tổ hợp shot hoặc chuỗi liên tiếp.",
                "Đồng bộ chu kỳ tự động theo tín hiệu counter PLC/PC.",
            ],
            scope_badge="Horizontal Bounding Box (HBB)",
            is_compatible=is_bbox,
            lock_reason="Chỉ dành cho Horizontal Bounding Box (HBB)",
            parent=self,
        )
        card_multishot.clicked.connect(self._on_type_selected)
        row1.addWidget(card_multishot, 1)

        main_layout.addLayout(row1, 1)

        # ---- ROW 2: 2 CARDS OBB & INSTANCE SEGMENTATION ----
        lbl_row2 = QtWidgets.QLabel("🧭 🎨 NHÓM 2: TÁC VỤ CHUYÊN BIỆT CHO ORIENTED BOUNDING BOX (OBB) & INSTANCE SEGMENTATION (2 Cards)")
        lbl_row2.setStyleSheet("font-size: 10pt; font-weight: 700; color: #0f766e; padding-top: 4px;")
        main_layout.addWidget(lbl_row2)

        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(14)

        card_obb = TaskTypeCard(
            task_type='OBB_INSPECTION',
            icon_str="🧭",
            title="OBB Inspector Studio",
            tag="Oriented Bounding Box (OBB) / Góc, Toán Tử & ROI Xoay",
            tag_color="#0f766e",
            desc_lines=[
                "Kiểm tra góc nghiêng OBB (-90°..+90° hoặc 0°..180°), hỗ trợ khoảng vắt qua ±90°.",
                "Toán tử góc tương đối |∠A - ∠B| (mod 180°), kích thước thực OBB & khoảng cách tâm.",
                "Vùng ROI chuyên biệt cho OBB (khớp 4 đỉnh đa giác + tự xoay ROI theo góc nhãn Anchor).",
            ],
            scope_badge="Oriented Bounding Box (OBB)",
            is_compatible=is_obb,
            lock_reason="Chỉ dành cho Oriented Bounding Box (OBB)",
            parent=self,
        )
        card_obb.clicked.connect(self._on_type_selected)
        row2.addWidget(card_obb, 1)

        card_seg = TaskTypeCard(
            task_type='SEG_INSPECTION',
            icon_str="🎨",
            title="Segmentation Inspector Studio",
            tag="Instance Segmentation / Diện Tích, Tỷ Lệ & ROI Mask",
            tag_color="#a21caf",
            desc_lines=[
                "Kiểm tra diện tích thực (px²), chu vi & tổng diện tích vết lỗi theo Mask.",
                "So sánh diện tích S(A) với S(B)/k, tỷ lệ che phủ & diện tích giao Mask (A ∩ B).",
                "Vùng ROI chuyên biệt cho Mask (tỷ lệ % diện tích mask nằm trong/ngoài ROI).",
            ],
            scope_badge="Instance Segmentation",
            is_compatible=is_seg,
            lock_reason="Chỉ dành cho Instance Segmentation",
            parent=self,
        )
        card_seg.clicked.connect(self._on_type_selected)
        row2.addWidget(card_seg, 1)

        main_layout.addLayout(row2, 1)

        # Bottom Bar
        bottom_layout = QtWidgets.QHBoxLayout()
        bottom_layout.addStretch()

        btn_cancel = QtWidgets.QPushButton("Hủy Bỏ")
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.setFixedSize(110, 34)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #e2e8f0; color: #334155; border: none;
                border-radius: 6px; font-weight: 600;
            }
            QPushButton:hover { background-color: #cbd5e1; color: #0f172a; }
        """)
        btn_cancel.clicked.connect(self.reject)
        bottom_layout.addWidget(btn_cancel)
        main_layout.addLayout(bottom_layout)

    def _on_type_selected(self, task_type: str):
        self.selected_type = task_type
        self.accept()
