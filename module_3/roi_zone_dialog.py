"""
Module: roi_zone_dialog.py
Mục đích: Hộp thoại cấu hình độc lập cho "ROI Zone Inspector" (Khoanh Vùng ROI & Vùng Che Đa Vùng).
Phạm vi: ĐỘC LẬP THEO TỪNG TAB MODEL (Phù hợp với từng góc chụp riêng biệt của mỗi Shot trên dây chuyền).

Tính năng:
1. MultiZoneCanvasWidget:
   - Tải ảnh phôi mẫu hoặc snapshot từ camera.
   - Thao tác đa vùng trực quan: Kéo chuột vẽ vùng mới, bấm chọn vùng, di chuyển (move), co giãn (8 resize handles).
   - Tự do phân loại từng vùng:
     * INSPECTION (🟢 Vùng Kiểm Tra Lỗi): Bắt lỗi nếu nhãn mục tiêu xuất hiện trong vùng.
     * EXCLUSION (🔴 Vùng Che / Bỏ Qua Nhiễu): Triệt tiêu bóng lóa, logo cố định, khuôn cắt.
     * PRESENCE (🔵 Vùng Hiện Diện Linh Kiện): Bắt buộc phải có linh kiện (≥ min_count), thiếu là NG.
2. Tích hợp thanh ghi PLC đồng bộ 100% với Task Rule Calculator:
   - assign_register, value_state, value_ok, value_ng, action_on_fail.
3. Lưu trữ vào bảng task_roi_rules và đồng bộ tức thì vào RAM Process_Model.dict_active_tasks.
"""

import json
import os
import uuid
import cv2
import numpy as np
from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt, QRectF, QPointF, QRect, QPoint
from PyQt5.QtGui import QPainter, QPen, QBrush, QColor, QFont, QImage, QPixmap, QCursor, QPainterPath

from app_logger.app_logger import get_logger
from module_3.task_calculator_db import (
    save_roi_task_and_rule,
    get_roi_rule
)

_log = get_logger('module_3.roi_zone_dialog')

# 8 Handle identifiers
HANDLE_NONE = 0
HANDLE_TL = 1
HANDLE_T  = 2
HANDLE_TR = 3
HANDLE_R  = 4
HANDLE_BR = 5
HANDLE_B  = 6
HANDLE_BL = 7
HANDLE_L  = 8
HANDLE_SIZE = 8


class MultiZoneCanvasWidget(QtWidgets.QWidget):
    """
    Widget hiển thị ảnh phôi mẫu và cho phép tương tác đa vùng ROI (Multi-Zone ROI).
    Hỗ trợ:
    - Kéo chuột tạo vùng mới
    - Chọn vùng, di chuyển vùng (drag move)
    - Co giãn vùng qua 8 handles (resize handles)
    - Xóa vùng bằng phím Delete
    - Tọa độ chuẩn hóa (0.0 -> 1.0)
    """
    zoneSelected = QtCore.pyqtSignal(int)
    zonesChanged = QtCore.pyqtSignal()
    anchorRefPicked = QtCore.pyqtSignal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 420)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

        self.pixmap: QPixmap = None
        self.image_w = 0
        self.image_h = 0
        self.sample_image_path = None

        # Danh sách các vùng ROI: [ { 'id', 'name', 'zone_type', 'rect': [x1,y1,x2,y2], 'target_label', 'min_count' }, ... ]
        self.zones = []
        self.selected_idx = -1

        # Trạng thái chuột tương tác
        self._interaction_mode = 'NONE'  # 'NONE', 'CREATING', 'MOVING', 'RESIZING', 'DRAGGING_ANCHOR'
        self._active_handle = HANDLE_NONE
        self._drag_start_pos = None
        self._drag_current_pos = None
        self._original_rect = None  # [x1, y1, x2, y2] normalized khi bắt đầu drag/resize
        self._pick_anchor_mode = False

    def load_image_from_path(self, file_path: str) -> bool:
        """Tải ảnh từ tệp tin cục bộ."""
        if not os.path.exists(file_path):
            return False
        pm = QPixmap(file_path)
        if pm.isNull():
            return False
        self.pixmap = pm
        self.image_w = pm.width()
        self.image_h = pm.height()
        self.sample_image_path = file_path
        self.update()
        return True

    def set_pick_anchor_mode(self, enabled: bool):
        """Bật/tắt chế độ click chọn tọa độ tâm nhãn mẫu (Anchor Ref) trực tiếp trên ảnh."""
        self._pick_anchor_mode = bool(enabled)
        self.setCursor(Qt.CrossCursor if self._pick_anchor_mode else Qt.ArrowCursor)
        self.update()

    @staticmethod
    def _get_zone_anchor_ref(z: dict) -> tuple:
        """Lấy tọa độ chuẩn hóa (ref_ax, ref_ay) của tâm nhãn mẫu cho vùng ở chế độ OFFSET."""
        rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
        roi_cx = (rect[0] + rect[2]) / 2.0
        roi_cy = (rect[1] + rect[3]) / 2.0
        ref_pos = z.get('anchor_ref_pos')
        if isinstance(ref_pos, (list, tuple)) and len(ref_pos) == 2:
            try:
                return max(0.0, min(1.0, float(ref_pos[0]))), max(0.0, min(1.0, float(ref_pos[1])))
            except (ValueError, TypeError):
                pass
        dx = float(z.get('offset_dx', 0.0) or 0.0)
        dy = float(z.get('offset_dy', 0.0) or 0.0)
        return max(0.0, min(1.0, roi_cx - dx)), max(0.0, min(1.0, roi_cy - dy))

    @staticmethod
    def _sync_zone_offset_from_rect(z: dict):
        """Cập nhật lại (offset_dx, offset_dy) = (roi_center - anchor_ref) khi kéo/resize ROI."""
        if not z.get('follow_label_enabled'):
            return
        if str(z.get('follow_mode') or 'CENTER').upper() != 'OFFSET':
            return
        ref_pos = z.get('anchor_ref_pos')
        if not (isinstance(ref_pos, (list, tuple)) and len(ref_pos) == 2):
            return
        rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
        roi_cx = (rect[0] + rect[2]) / 2.0
        roi_cy = (rect[1] + rect[3]) / 2.0
        z['offset_dx'] = round(roi_cx - float(ref_pos[0]), 4)
        z['offset_dy'] = round(roi_cy - float(ref_pos[1]), 4)

    def load_image_from_numpy(self, img_rgb: np.ndarray) -> bool:
        """Tải ảnh trực tiếp từ mảng numpy RGB (ví dụ từ camera)."""
        if img_rgb is None or img_rgb.size == 0:
            return False
        h, w = img_rgb.shape[:2]
        bytes_per_line = 3 * w
        qimg = QImage(img_rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        self.pixmap = QPixmap.fromImage(qimg)
        self.image_w = w
        self.image_h = h
        self.update()
        return True

    def set_zones(self, zones_list: list):
        """Đặt danh sách các vùng ROI hiện có."""
        self.zones = []
        for z in (zones_list or []):
            if isinstance(z, dict):
                rect = z.get('rect', [0.1, 0.1, 0.4, 0.4])
                self.zones.append({
                    'id': str(z.get('id') or uuid.uuid4().hex[:6]),
                    'name': str(z.get('name') or f"Vùng_{len(self.zones)+1}"),
                    'rule_enabled': bool(z.get('rule_enabled', True)),
                    'zone_type': str(z.get('zone_type') or 'INSPECTION').upper(),
                    'rect': [
                        max(0.0, min(1.0, float(rect[0]))),
                        max(0.0, min(1.0, float(rect[1]))),
                        max(0.0, min(1.0, float(rect[2]))),
                        max(0.0, min(1.0, float(rect[3])))
                    ],
                    'target_label': str(z.get('target_label') or 'ALL'),
                    'position_mode': str(z.get('position_mode') or 'CENTER').upper(),
                    'exclusion_scope': str(z.get('exclusion_scope') or 'INSIDE').strip().upper(),
                    'min_count': int(z.get('target_count', z.get('min_count', 1))),
                    'target_count': int(z.get('target_count', z.get('min_count', 1))),
                    'count_operator': str(z.get('count_operator') or '<').strip(),
                    'target_role': str(z.get('target_role') or 'OK_LABEL').strip().upper(),
                    'condition_true_result': str(z.get('condition_true_result') or 'NG').strip().upper(),
                    'size_filter_enabled': bool(z.get('size_filter_enabled', False)),
                    'width_enabled': bool(z.get('width_enabled', True)),
                    'width_op': str(z.get('width_op') or '>').strip(),
                    'width_val': int(round(float(z.get('width_val', 0) or 0))),
                    'height_enabled': bool(z.get('height_enabled', True)),
                    'height_op': str(z.get('height_op') or '>').strip(),
                    'height_val': int(round(float(z.get('height_val', 0) or 0))),
                    'size_logic': str(z.get('size_logic') or 'AND').strip().upper(),
                    'follow_label_enabled': bool(z.get('follow_label_enabled', False)),
                    'anchor_label': str(z.get('anchor_label') or ''),
                    'follow_mode': str(z.get('follow_mode') or 'CENTER').upper(),
                    'offset_dx': round(float(z.get('offset_dx', 0.0) or 0.0), 4),
                    'offset_dy': round(float(z.get('offset_dy', 0.0) or 0.0), 4),
                    'anchor_ref_pos': list(z['anchor_ref_pos']) if isinstance(z.get('anchor_ref_pos'), (list, tuple)) and len(z.get('anchor_ref_pos')) == 2 else None,
                })
        self.selected_idx = 0 if self.zones else -1
        self.update()
        self.zonesChanged.emit()
        self.zoneSelected.emit(self.selected_idx)

    def get_zones(self) -> list:
        """Lấy danh sách các vùng ROI đã chuẩn hóa."""
        return self.zones

    def add_new_zone(
        self,
        zone_type='INSPECTION',
        target_label='ALL',
        rect=None,
        follow_label_enabled=False,
        anchor_label='',
        follow_mode='CENTER',
        position_mode='CENTER',
        target_count=None,
        count_operator='<',
        target_role='OK_LABEL',
        rule_enabled=True,
        exclusion_scope='INSIDE',
        condition_true_result='NG'
    ):
        """Thêm thủ công một vùng ROI mới."""
        if rect is None:
            rect = [0.15, 0.15, 0.55, 0.55]
        cnt_val = int(target_count) if target_count is not None else (1 if zone_type == 'PRESENCE' else 0)
        new_z = {
            'id': uuid.uuid4().hex[:6],
            'name': f"Vùng {len(self.zones)+1}",
            'rule_enabled': bool(rule_enabled),
            'zone_type': zone_type,
            'rect': rect,
            'target_label': target_label,
            'position_mode': str(position_mode or 'CENTER').upper(),
            'exclusion_scope': str(exclusion_scope or 'INSIDE').strip().upper(),
            'min_count': cnt_val,
            'target_count': cnt_val,
            'count_operator': str(count_operator or '<').strip(),
            'target_role': str(target_role or 'OK_LABEL').strip().upper(),
            'condition_true_result': str(condition_true_result or 'NG').strip().upper(),
            'size_filter_enabled': False,
            'width_enabled': True,
            'width_op': '>',
            'width_val': 0,
            'height_enabled': True,
            'height_op': '>',
            'height_val': 0,
            'size_logic': 'AND',
            'follow_label_enabled': follow_label_enabled,
            'anchor_label': anchor_label,
            'follow_mode': follow_mode,
            'offset_dx': 0.0,
            'offset_dy': 0.0,
            'anchor_ref_pos': None,
        }
        self.zones.append(new_z)
        self.selected_idx = len(self.zones) - 1
        self.update()
        self.zonesChanged.emit()
        self.zoneSelected.emit(self.selected_idx)

    def delete_selected_zone(self):
        """Xóa vùng đang được chọn."""
        if 0 <= self.selected_idx < len(self.zones):
            self.zones.pop(self.selected_idx)
            if self.selected_idx >= len(self.zones):
                self.selected_idx = len(self.zones) - 1
            self.update()
            self.zonesChanged.emit()
            self.zoneSelected.emit(self.selected_idx)

    def clear_all_zones(self):
        """Xóa toàn bộ các vùng ROI."""
        self.zones.clear()
        self.selected_idx = -1
        self.update()
        self.zonesChanged.emit()
        self.zoneSelected.emit(-1)

    def select_zone(self, index: int):
        """Chọn vùng theo chỉ mục."""
        if 0 <= index < len(self.zones):
            self.selected_idx = index
        else:
            self.selected_idx = -1
        self.update()
        self.zoneSelected.emit(self.selected_idx)

    # ----------------------- TÍNH TOÁN HÌNH HỌC & CANVAS -----------------------
    def _get_draw_rect(self) -> QRect:
        """Tính toán khung vẽ ảnh giữ nguyên tỷ lệ (aspect ratio)."""
        w, h = self.width(), self.height()
        if not self.pixmap or self.pixmap.isNull():
            return QRect(12, 12, max(10, w - 24), max(10, h - 24))

        pw, ph = self.pixmap.width(), self.pixmap.height()
        scale = min((w - 24) / max(1, pw), (h - 24) / max(1, ph))
        tw = int(pw * scale)
        th = int(ph * scale)
        tx = (w - tw) // 2
        ty = (h - th) // 2
        return QRect(tx, ty, tw, th)

    def _norm_to_px(self, norm_rect: list, draw_rect: QRect) -> QRect:
        """Chuyển tọa độ chuẩn hóa [x1, y1, x2, y2] sang QRect pixel trên màn hình."""
        x1, y1, x2, y2 = norm_rect
        px1 = draw_rect.left() + int(x1 * draw_rect.width())
        py1 = draw_rect.top() + int(y1 * draw_rect.height())
        pw = int((x2 - x1) * draw_rect.width())
        ph = int((y2 - y1) * draw_rect.height())
        return QRect(px1, py1, max(2, pw), max(2, ph))

    def _px_to_norm(self, px_pt: QPoint, draw_rect: QRect) -> tuple:
        """Chuyển tọa độ pixel widget sang tọa độ chuẩn hóa (0.0 - 1.0)."""
        nx = (px_pt.x() - draw_rect.left()) / max(1.0, float(draw_rect.width()))
        ny = (px_pt.y() - draw_rect.top()) / max(1.0, float(draw_rect.height()))
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def _get_handles_for_rect(self, qrect: QRect) -> dict:
        """Trả về vị trí 8 handles của hình chữ nhật pixel."""
        x1, y1, x2, y2 = qrect.left(), qrect.top(), qrect.right(), qrect.bottom()
        mx = (x1 + x2) // 2
        my = (y1 + y2) // 2
        hs = HANDLE_SIZE // 2
        return {
            HANDLE_TL: QRect(x1 - hs, y1 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_T:  QRect(mx - hs, y1 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_TR: QRect(x2 - hs, y1 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_R:  QRect(x2 - hs, my - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_BR: QRect(x2 - hs, y2 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_B:  QRect(mx - hs, y2 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_BL: QRect(x1 - hs, y2 - hs, HANDLE_SIZE, HANDLE_SIZE),
            HANDLE_L:  QRect(x1 - hs, my - hs, HANDLE_SIZE, HANDLE_SIZE),
        }

    def _hit_test_handle(self, pt: QPoint, qrect: QRect) -> int:
        """Kiểm tra xem điểm pt có trúng vào handle nào trong 8 handle không."""
        handles = self._get_handles_for_rect(qrect)
        for h_id, h_rect in handles.items():
            if h_rect.adjusted(-2, -2, 2, 2).contains(pt):
                return h_id
        return HANDLE_NONE

    # ----------------------- VẼ GIAO DIỆN (PAINT EVENT) -----------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Nền canvas tối chuyên nghiệp
        painter.fillRect(self.rect(), QColor("#0f172a"))
        draw_rect = self._get_draw_rect()

        if self.pixmap and not self.pixmap.isNull():
            painter.drawPixmap(draw_rect, self.pixmap)
        else:
            # Lưới placeholder khi chưa tải ảnh
            painter.setPen(QPen(QColor("#1e293b"), 1, Qt.DotLine))
            step = 32
            for x in range(draw_rect.left(), draw_rect.right(), step):
                painter.drawLine(x, draw_rect.top(), x, draw_rect.bottom())
            for y in range(draw_rect.top(), draw_rect.bottom(), step):
                painter.drawLine(draw_rect.left(), y, draw_rect.right(), y)

            painter.setPen(QColor("#64748b"))
            painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
            painter.drawText(
                draw_rect, Qt.AlignCenter,
                "Chưa có ảnh mẫu\nNhấn '📂 Tải Ảnh Mẫu' hoặc '📸 Lấy Ảnh Camera'\nKéo chuột vẽ trực tiếp các vùng ROI lên khung nhìn"
            )

        # Viền bao quanh khung ảnh
        painter.setPen(QPen(QColor("#334155"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(draw_rect)

        # =========================================================================
        # HIỆU ỨNG LÀM ĐEN MỜ / HIGHLIGHT VÙNG ROI (DIMMING & HIGHLIGHT EFFECT)
        # =========================================================================
        # 1. Với các vùng INSPECTION, PRESENCE, HIGHLIGHT (rule_enabled=False) và EXCLUSION (OUTSIDE):
        #    -> Vùng NGOÀI các ROI này sẽ bị làm đen mờ (dimmed) để làm nổi bật (highlight) khu vực giữ lại.
        clear_rects = []
        for z in self.zones:
            rule_en = bool(z.get('rule_enabled', True))
            z_type = z.get('zone_type', 'INSPECTION')
            ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
            if (not rule_en) or z_type in ('INSPECTION', 'PRESENCE') or (z_type == 'EXCLUSION' and ex_scope == 'OUTSIDE'):
                clear_rects.append(self._norm_to_px(z['rect'], draw_rect))

        # Nếu đang kéo chuột vẽ vùng mới (Drafting) và chưa phải EXCLUSION:
        if self._interaction_mode == 'CREATING' and self._drag_start_pos and self._drag_current_pos:
            x1 = min(self._drag_start_pos.x(), self._drag_current_pos.x())
            y1 = min(self._drag_start_pos.y(), self._drag_current_pos.y())
            w = abs(self._drag_start_pos.x() - self._drag_current_pos.x())
            h = abs(self._drag_start_pos.y() - self._drag_current_pos.y())
            clear_rects.append(QRect(x1, y1, w, h))

        if clear_rects:
            full_path = QPainterPath()
            full_path.addRect(QRectF(draw_rect))
            keep_clear_path = QPainterPath()
            for r in clear_rects:
                keep_clear_path.addRect(QRectF(r))
            outside_dim_path = full_path.subtracted(keep_clear_path)
            # Phủ lớp mờ đen bán trong suốt ngoài vùng kiểm tra (Highlight Spotlight)
            painter.fillPath(outside_dim_path, QColor(0, 0, 0, 140))

        # 2. Với vùng EXCLUSION (INSIDE - Vùng Che bên trong):
        #    -> Vùng BÊN TRONG ROI EXCLUSION sẽ bị làm đen mờ (che / mask), ngoài vùng giữ ảnh gốc
        for z in self.zones:
            ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
            if bool(z.get('rule_enabled', True)) and z.get('zone_type') == 'EXCLUSION' and ex_scope != 'OUTSIDE':
                ex_box = self._norm_to_px(z['rect'], draw_rect)
                painter.fillRect(ex_box, QColor(0, 0, 0, 160))

        # Vẽ từng vùng ROI
        for idx, z in enumerate(self.zones):
            is_sel = (idx == self.selected_idx)
            rule_en = bool(z.get('rule_enabled', True))
            z_type = z.get('zone_type', 'INSPECTION')
            q_box = self._norm_to_px(z['rect'], draw_rect)
            is_follow = bool(z.get('follow_label_enabled', False))
            anchor_lbl = str(z.get('anchor_label') or '')

            # Phối màu theo chế độ / loại vùng
            if not rule_en:
                border_color = QColor(6, 182, 212)   # Xanh Cyan nổi bật (Chỉ Highlight)
                fill_color = QColor(6, 182, 212, 24)
                type_tag = "HIGHLIGHT"
            elif z_type == 'EXCLUSION':
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                if ex_scope == 'OUTSIDE':
                    border_color = QColor(168, 85, 247)   # Tím (Bỏ qua bên ngoài ROI, chỉ giữ bên trong)
                    fill_color = QColor(168, 85, 247, 26)
                    type_tag = "BỎ QUA NGOÀI ROI"
                else:
                    border_color = QColor(239, 68, 68)    # Đỏ cam (Mask / Bỏ qua bên trong ROI)
                    fill_color = QColor(239, 68, 68, 30)
                    type_tag = "MASK (BỎ QUA TRONG)"
            elif z_type == 'PRESENCE':
                border_color = QColor(59, 130, 246)  # Xanh dương (Hiện diện / Đếm số lượng)
                fill_color = QColor(59, 130, 246, 30)
                t_cnt = int(z.get('target_count', z.get('min_count', 1)))
                c_op = str(z.get('count_operator') or '<').strip()
                t_role = str(z.get('target_role') or 'OK_LABEL').strip().upper()
                role_tag = "NG" if t_role == 'NG_LABEL' else "OK"
                type_tag = f"HIỆN DIỆN · {role_tag} (NG nếu {c_op}{t_cnt})"
            else:  # INSPECTION
                border_color = QColor(16, 185, 129)  # Xanh ngọc (Kiểm tra lỗi)
                fill_color = QColor(16, 185, 129, 30)
                pos_mode = str(z.get('position_mode') or 'CENTER').upper()
                pos_tag_map = {
                    'EDGE': ' · CẠNH',
                    'EDGE_LEFT': ' · CẠNH TRÁI',
                    'EDGE_RIGHT': ' · CẠNH PHẢI',
                    'EDGE_TOP': ' · CẠNH TRÊN',
                    'EDGE_BOTTOM': ' · CẠNH DƯỚI',
                }
                type_tag = f"KIỂM TRA{pos_tag_map.get(pos_mode, '')}"

            # Fill
            painter.fillRect(q_box, fill_color)

            # Border
            if is_sel:
                pen = QPen(QColor(245, 158, 11), 2.5, Qt.DashLine)  # Hổ phách nếu đang chọn
            else:
                pen = QPen(border_color, 1.8, Qt.SolidLine)
            painter.setPen(pen)
            painter.drawRect(q_box)

            # Badge tiêu đề vùng (hiển thị kèm icon bám nhãn 🎯 nếu kích hoạt)
            follow_str = f" 🎯{anchor_lbl}" if is_follow and anchor_lbl else (" 🎯Follow" if is_follow else "")
            if not rule_en:
                badge_text = f"[{type_tag}{follow_str}] {z.get('name', '')}"
            else:
                badge_text = f"[{type_tag}{follow_str}] {z.get('name', '')} ({z.get('target_label', 'ALL')})"
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            fm = painter.fontMetrics()
            tw = fm.width(badge_text) + 12
            th = fm.height() + 4

            bx = q_box.left()
            by = max(draw_rect.top(), q_box.top() - th - 2)
            badge_rect = QRect(bx, by, tw, th)

            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(border_color if not is_sel else QColor(245, 158, 11)))
            painter.drawRoundedRect(badge_rect, 3, 3)

            painter.setPen(QColor("#ffffff") if not is_sel else QColor("#0f172a"))
            painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

            # Nếu là vùng bám nhãn định vị: Vẽ biểu tượng tâm ngắm (crosshair target) ở tâm ROI
            # Nếu kiểu OFFSET: vẽ thêm điểm Tâm Nhãn Mẫu (kéo thả được) và đường nét đứt vàng hiển thị khoảng cách (ΔX, ΔY)
            if is_follow:
                mcx = q_box.center().x()
                mcy = q_box.center().y()
                painter.setPen(QPen(border_color if not is_sel else QColor(245, 158, 11), 1.5, Qt.DashLine))
                painter.drawLine(mcx - 10, mcy, mcx + 10, mcy)
                painter.drawLine(mcx, mcy - 10, mcx, mcy + 10)
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPoint(mcx, mcy), 5, 5)

                if str(z.get('follow_mode') or 'CENTER').upper() == 'OFFSET':
                    ref_ax, ref_ay = self._get_zone_anchor_ref(z)
                    ax_px = draw_rect.left() + int(round(ref_ax * draw_rect.width()))
                    ay_px = draw_rect.top() + int(round(ref_ay * draw_rect.height()))
                    # Đường nét đứt vàng nối tâm nhãn mẫu -> tâm ROI
                    painter.setPen(QPen(QColor(250, 204, 21), 2.0, Qt.DashLine))
                    painter.drawLine(ax_px, ay_px, mcx, mcy)
                    # Điểm mốc Tâm Nhãn Mẫu (Anchor Ref) màu vàng-hồng nổi bật (kéo thả được)
                    painter.setPen(QPen(QColor(244, 63, 94), 2.0, Qt.SolidLine))
                    painter.setBrush(QBrush(QColor(250, 204, 21)))
                    painter.drawEllipse(QPoint(ax_px, ay_px), 7 if is_sel else 5, 7 if is_sel else 5)
                    painter.setPen(QPen(QColor("#0f172a"), 1.5))
                    painter.drawLine(ax_px - 10, ay_px, ax_px + 10, ay_px)
                    painter.drawLine(ax_px, ay_px - 10, ax_px, ay_px + 10)

                    # Nhãn nhỏ hiển thị tâm mẫu + độ lệch
                    dx_v = float(z.get('offset_dx', 0.0) or 0.0)
                    dy_v = float(z.get('offset_dy', 0.0) or 0.0)
                    ref_tag = f"🎯 Tâm mẫu ({anchor_lbl or 'Anchor'}) | ΔX={dx_v:+.3f}, ΔY={dy_v:+.3f}"
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    rfm = painter.fontMetrics()
                    rtw = rfm.width(ref_tag) + 10
                    rth = rfm.height() + 4
                    rbx = max(draw_rect.left(), min(ax_px + 10, draw_rect.right() - rtw))
                    rby = max(draw_rect.top(), min(ay_px - rth - 4, draw_rect.bottom() - rth))
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QBrush(QColor(15, 23, 42, 210)))
                    painter.drawRoundedRect(QRect(rbx, rby, rtw, rth), 3, 3)
                    painter.setPen(QColor(250, 204, 21))
                    painter.drawText(QRect(rbx, rby, rtw, rth), Qt.AlignCenter, ref_tag)

            # Nếu đang chọn: Vẽ 8 resize handles
            if is_sel:
                handles = self._get_handles_for_rect(q_box)
                painter.setPen(QPen(QColor(245, 158, 11), 1.5))
                painter.setBrush(QBrush(QColor("#ffffff")))
                for h_rect in handles.values():
                    painter.drawRect(h_rect)

        # Banner hướng dẫn khi đang bật chế độ chấm tâm nhãn mẫu
        if self._pick_anchor_mode:
            banner_rect = QRect(draw_rect.left() + 10, draw_rect.top() + 10, min(520, max(200, draw_rect.width() - 20)), 32)
            painter.setPen(QPen(QColor(250, 204, 21), 1.5))
            painter.setBrush(QBrush(QColor(15, 23, 42, 225)))
            painter.drawRoundedRect(banner_rect, 6, 6)
            painter.setPen(QColor(250, 204, 21))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(banner_rect, Qt.AlignCenter, "📍 Click vào TÂM của Nhãn Định Vị (Anchor) trên ảnh mẫu để lưu khoảng cách!")

        # Vẽ vùng đang được kéo tạo mới (Drafting)
        if self._interaction_mode == 'CREATING' and self._drag_start_pos and self._drag_current_pos:
            x1 = min(self._drag_start_pos.x(), self._drag_current_pos.x())
            y1 = min(self._drag_start_pos.y(), self._drag_current_pos.y())
            w = abs(self._drag_start_pos.x() - self._drag_current_pos.x())
            h = abs(self._drag_start_pos.y() - self._drag_current_pos.y())
            draft_rect = QRect(x1, y1, w, h)

            painter.fillRect(draft_rect, QColor(16, 185, 129, 60))
            painter.setPen(QPen(QColor(16, 185, 129), 2, Qt.DashLine))
            painter.drawRect(draft_rect)

    # ----------------------- SỰ KIỆN CHUỘT (INTERACTION) -----------------------
    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        draw_rect = self._get_draw_rect()
        pt = event.pos()

        # 0. Chế độ click đặt điểm Tâm Nhãn Mẫu (Anchor Ref) cho kiểu OFFSET
        if self._pick_anchor_mode and 0 <= self.selected_idx < len(self.zones) and draw_rect.contains(pt):
            nx, ny = self._px_to_norm(pt, draw_rect)
            z = self.zones[self.selected_idx]
            z['anchor_ref_pos'] = [round(nx, 4), round(ny, 4)]
            self._sync_zone_offset_from_rect(z)
            self._pick_anchor_mode = False
            self.setCursor(Qt.ArrowCursor)
            self.update()
            self.anchorRefPicked.emit(z['offset_dx'], z['offset_dy'])
            self.zonesChanged.emit()
            return

        # 0b. Kiểm tra click kéo điểm Tâm Nhãn Mẫu (🎯 Anchor Ref) của vùng đang chọn ở chế độ OFFSET
        if 0 <= self.selected_idx < len(self.zones):
            sel_z = self.zones[self.selected_idx]
            if sel_z.get('follow_label_enabled') and str(sel_z.get('follow_mode') or 'CENTER').upper() == 'OFFSET':
                ref_ax, ref_ay = self._get_zone_anchor_ref(sel_z)
                ax_px = draw_rect.left() + int(round(ref_ax * draw_rect.width()))
                ay_px = draw_rect.top() + int(round(ref_ay * draw_rect.height()))
                if abs(pt.x() - ax_px) <= 13 and abs(pt.y() - ay_px) <= 13:
                    self._interaction_mode = 'DRAGGING_ANCHOR'
                    self._drag_start_pos = pt
                    return

        # Kiểm tra click vào handles của vùng đang chọn trước
        if 0 <= self.selected_idx < len(self.zones):
            sel_rect = self._norm_to_px(self.zones[self.selected_idx]['rect'], draw_rect)
            handle = self._hit_test_handle(pt, sel_rect)
            if handle != HANDLE_NONE:
                self._interaction_mode = 'RESIZING'
                self._active_handle = handle
                self._drag_start_pos = pt
                self._original_rect = list(self.zones[self.selected_idx]['rect'])
                return

        # Kiểm tra click vào bên trong một vùng nào đó
        clicked_zone_idx = -1
        for idx in reversed(range(len(self.zones))):
            z_rect = self._norm_to_px(self.zones[idx]['rect'], draw_rect)
            if z_rect.contains(pt):
                clicked_zone_idx = idx
                break

        if clicked_zone_idx >= 0:
            self.selected_idx = clicked_zone_idx
            self._interaction_mode = 'MOVING'
            self._drag_start_pos = pt
            self._original_rect = list(self.zones[clicked_zone_idx]['rect'])
            self.update()
            self.zoneSelected.emit(self.selected_idx)
            return

        # Nếu click vào vùng trống trong khung ảnh -> Bắt đầu vẽ tạo vùng mới
        if draw_rect.contains(pt):
            self.selected_idx = -1
            self._interaction_mode = 'CREATING'
            self._drag_start_pos = pt
            self._drag_current_pos = pt
            self.update()
            self.zoneSelected.emit(-1)

    def mouseMoveEvent(self, event):
        draw_rect = self._get_draw_rect()
        pt = event.pos()

        if self._pick_anchor_mode:
            self.setCursor(Qt.CrossCursor if draw_rect.contains(pt) else Qt.ArrowCursor)
            return

        # 0. Đang kéo điểm Tâm Nhãn Mẫu (Anchor Ref)
        if self._interaction_mode == 'DRAGGING_ANCHOR' and 0 <= self.selected_idx < len(self.zones):
            nx, ny = self._px_to_norm(pt, draw_rect)
            z = self.zones[self.selected_idx]
            z['anchor_ref_pos'] = [round(nx, 4), round(ny, 4)]
            self._sync_zone_offset_from_rect(z)
            self.update()
            self.zonesChanged.emit()
            return

        # 1. Đang kéo tạo vùng mới
        if self._interaction_mode == 'CREATING':
            self._drag_current_pos = pt
            self.update()
            return

        # 2. Đang di chuyển vùng (Move)
        if self._interaction_mode == 'MOVING' and 0 <= self.selected_idx < len(self.zones):
            dx_norm = (pt.x() - self._drag_start_pos.x()) / max(1.0, float(draw_rect.width()))
            dy_norm = (pt.y() - self._drag_start_pos.y()) / max(1.0, float(draw_rect.height()))

            ox1, oy1, ox2, oy2 = self._original_rect
            w = ox2 - ox1
            h = oy2 - oy1

            nx1 = max(0.0, min(1.0 - w, ox1 + dx_norm))
            ny1 = max(0.0, min(1.0 - h, oy1 + dy_norm))
            nx2 = nx1 + w
            ny2 = ny1 + h

            self.zones[self.selected_idx]['rect'] = [round(nx1, 4), round(ny1, 4), round(nx2, 4), round(ny2, 4)]
            self._sync_zone_offset_from_rect(self.zones[self.selected_idx])
            self.update()
            self.zonesChanged.emit()
            return

        # 3. Đang co giãn vùng (Resize)
        if self._interaction_mode == 'RESIZING' and 0 <= self.selected_idx < len(self.zones):
            dx_norm = (pt.x() - self._drag_start_pos.x()) / max(1.0, float(draw_rect.width()))
            dy_norm = (pt.y() - self._drag_start_pos.y()) / max(1.0, float(draw_rect.height()))

            ox1, oy1, ox2, oy2 = self._original_rect
            nx1, ny1, nx2, ny2 = ox1, oy1, ox2, oy2

            if self._active_handle in (HANDLE_TL, HANDLE_L, HANDLE_BL):
                nx1 = max(0.0, min(ox2 - 0.02, ox1 + dx_norm))
            if self._active_handle in (HANDLE_TR, HANDLE_R, HANDLE_BR):
                nx2 = max(ox1 + 0.02, min(1.0, ox2 + dx_norm))
            if self._active_handle in (HANDLE_TL, HANDLE_T, HANDLE_TR):
                ny1 = max(0.0, min(oy2 - 0.02, oy1 + dy_norm))
            if self._active_handle in (HANDLE_BL, HANDLE_B, HANDLE_BR):
                ny2 = max(oy1 + 0.02, min(1.0, oy2 + dy_norm))

            self.zones[self.selected_idx]['rect'] = [round(nx1, 4), round(ny1, 4), round(nx2, 4), round(ny2, 4)]
            self._sync_zone_offset_from_rect(self.zones[self.selected_idx])
            self.update()
            self.zonesChanged.emit()
            return

        # 4. Di chuột bình thường -> Đổi icon con trỏ chuột phù hợp
        if 0 <= self.selected_idx < len(self.zones):
            sel_z = self.zones[self.selected_idx]
            if sel_z.get('follow_label_enabled') and str(sel_z.get('follow_mode') or 'CENTER').upper() == 'OFFSET':
                ref_ax, ref_ay = self._get_zone_anchor_ref(sel_z)
                ax_px = draw_rect.left() + int(round(ref_ax * draw_rect.width()))
                ay_px = draw_rect.top() + int(round(ref_ay * draw_rect.height()))
                if abs(pt.x() - ax_px) <= 13 and abs(pt.y() - ay_px) <= 13:
                    self.setCursor(Qt.OpenHandCursor)
                    return

            sel_rect = self._norm_to_px(sel_z['rect'], draw_rect)
            handle = self._hit_test_handle(pt, sel_rect)
            if handle in (HANDLE_TL, HANDLE_BR):
                self.setCursor(Qt.SizeFDiagCursor)
                return
            elif handle in (HANDLE_TR, HANDLE_BL):
                self.setCursor(Qt.SizeBDiagCursor)
                return
            elif handle in (HANDLE_T, HANDLE_B):
                self.setCursor(Qt.SizeVerCursor)
                return
            elif handle in (HANDLE_L, HANDLE_R):
                self.setCursor(Qt.SizeHorCursor)
                return
            elif sel_rect.contains(pt):
                self.setCursor(Qt.SizeAllCursor)
                return

        # Kiểm tra hover trên các vùng khác
        for z in self.zones:
            if self._norm_to_px(z['rect'], draw_rect).contains(pt):
                self.setCursor(Qt.PointingHandCursor)
                return

        if draw_rect.contains(pt):
            self.setCursor(Qt.CrossCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        draw_rect = self._get_draw_rect()

        if self._interaction_mode == 'CREATING' and self._drag_start_pos and self._drag_current_pos:
            nx1, ny1 = self._px_to_norm(self._drag_start_pos, draw_rect)
            nx2, ny2 = self._px_to_norm(self._drag_current_pos, draw_rect)

            rx1, rx2 = min(nx1, nx2), max(nx1, nx2)
            ry1, ry2 = min(ny1, ny2), max(ny1, ny2)

            # Tối thiểu kích thước 2%
            if (rx2 - rx1) >= 0.02 and (ry2 - ry1) >= 0.02:
                new_zone = {
                    'id': uuid.uuid4().hex[:6],
                    'name': f"Vùng {len(self.zones)+1}",
                    'rule_enabled': True,
                    'zone_type': 'INSPECTION',
                    'rect': [round(rx1, 4), round(ry1, 4), round(rx2, 4), round(ry2, 4)],
                    'target_label': 'ALL',
                    'position_mode': 'CENTER',
                    'exclusion_scope': 'INSIDE',
                    'min_count': 0,
                    'target_count': 0,
                    'count_operator': '<',
                    'target_role': 'OK_LABEL',
                    'condition_true_result': 'NG',
                    'size_filter_enabled': False,
                    'width_enabled': True,
                    'width_op': '>',
                    'width_val': 0,
                    'height_enabled': True,
                    'height_op': '>',
                    'height_val': 0,
                    'size_logic': 'AND',
                    'follow_label_enabled': False,
                    'anchor_label': '',
                    'follow_mode': 'CENTER',
                    'offset_dx': 0.0,
                    'offset_dy': 0.0,
                    'anchor_ref_pos': None,
                }
                self.zones.append(new_zone)
                self.selected_idx = len(self.zones) - 1
                self.zonesChanged.emit()
                self.zoneSelected.emit(self.selected_idx)

        self._interaction_mode = 'NONE'
        self._active_handle = HANDLE_NONE
        self._drag_start_pos = None
        self._drag_current_pos = None
        self._original_rect = None
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete and 0 <= self.selected_idx < len(self.zones):
            self.delete_selected_zone()
        else:
            super().keyPressEvent(event)


# ==============================================================================
# ROI ZONE EDITOR DIALOG (CỬA SỔ CẤU HÌNH TÁC VỤ KHOANH VÙNG ROI)
# ==============================================================================
class RoiZoneEditorDialog(QtWidgets.QDialog):
    """
    Dialog cấu hình độc lập cho 'ROI Zone Inspector' (Khoanh Vùng ROI & Vùng Che Đa Vùng).
    Phạm vi: Riêng cho 1 tab Model tương ứng (single model scope).
    """

    def __init__(
        self,
        camera_id: int,
        model_id: int,
        task_data: dict,
        rule_data: dict = None,
        available_labels: list = None,
        cursor=None,
        connection=None,
        parent=None
    ):
        super().__init__(parent)
        self.camera_id = camera_id
        self.model_id = model_id
        self.task_data = task_data or {}
        self.rule_data = rule_data or {}
        self.available_labels = available_labels or []
        self.cursor = cursor
        self.connection = connection

        self.setWindowTitle(f"🖼️ ROI & Masking Configuration - Model {self.model_id}")
        self.setFont(QFont("Segoe UI", 10))
        self.resize(1450, 950)
        self.setMinimumSize(1380, 850)

        self._updating_form = False
        self._init_ui()
        self._load_data_to_form()

    def _init_ui(self):
        self.setStyleSheet("""
            QDialog {
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
            }
            QLabel, QLineEdit, QComboBox, QSpinBox, QCheckBox, QPushButton, QTableWidget, QGroupBox {
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
            }
        """)
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(16, 14, 16, 14)
        main_layout.setSpacing(12)

        # Header Bar
        header_layout = QtWidgets.QHBoxLayout()
        header_title = QtWidgets.QLabel("🖼️ ROI ZONE INSPECTOR")
        header_title.setFont(QFont("Segoe UI", 13, QFont.Bold))
        header_title.setStyleSheet("color: #0f172a;")
        header_layout.addWidget(header_title)

        header_layout.addStretch()

        badge_scope = QtWidgets.QLabel(f"Camera ID: {self.camera_id} | Model ID: {self.model_id}")
        badge_scope.setToolTip("TASK ROI ZONE INSPECTOR này hoạt động độc lập trên từng Model")
        badge_scope.setStyleSheet("""
            background-color: #e0f2fe;
            color: #0369a1;
            font-weight: bold;
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 10pt;
        """)
        header_layout.addWidget(badge_scope)
        main_layout.addLayout(header_layout)

        # Content 2 columns
        body_layout = QtWidgets.QHBoxLayout()
        body_layout.setSpacing(16)

        # ------------------- CỘT TRÁI: Multi-Zone Canvas & Tools -------------------
        left_box = QtWidgets.QGroupBox("🎨 Interactive Multi-Zone Canvas")
        left_box.setStyleSheet("""
            QGroupBox {
                font-weight: bold;
                border: 1px solid #cbd5e1;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
                color: #0f172a;
            }
        """)
        left_layout = QtWidgets.QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        # Top Tools Layout
        tools_layout = QtWidgets.QHBoxLayout()
        tools_layout.setSpacing(8)

        self.btn_load_img = QtWidgets.QPushButton("📂 Tải Ảnh Mẫu")
        self.btn_load_img.setCursor(Qt.PointingHandCursor)
        self.btn_load_img.setStyleSheet("""
            QPushButton {
                background-color: #f1f5f9;
                color: #1e293b;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                padding: 6px 10px;
                font-size: 10pt;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #e2e8f0; }
        """)
        self.btn_load_img.clicked.connect(self._on_load_sample_image)
        tools_layout.addWidget(self.btn_load_img)

        self.btn_add_zone = QtWidgets.QPushButton("➕ Thêm Vùng ROI")
        self.btn_add_zone.setCursor(Qt.PointingHandCursor)
        self.btn_add_zone.setStyleSheet("""
            QPushButton {
                background-color: #ecfdf5;
                color: #047857;
                border: 1px solid #a7f3d0;
                border-radius: 4px;
                padding: 6px 10px;
                font-size: 10pt;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #d1fae5; }
        """)
        self.btn_add_zone.clicked.connect(lambda: self.canvas.add_new_zone('INSPECTION'))
        tools_layout.addWidget(self.btn_add_zone)

        self.btn_del_zone = QtWidgets.QPushButton("🗑️ Xóa Vùng Chọn")
        self.btn_del_zone.setCursor(Qt.PointingHandCursor)
        self.btn_del_zone.setStyleSheet("""
            QPushButton {
                background-color: #fee2e2;
                color: #b91c1c;
                border: 1px solid #fca5a5;
                border-radius: 4px;
                padding: 6px 10px;
                font-size: 10pt;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #fecaca; }
        """)
        self.btn_del_zone.clicked.connect(self._on_delete_selected_zone)
        tools_layout.addWidget(self.btn_del_zone)

        self.btn_clear_all = QtWidgets.QPushButton("🧹 Xóa Hết")
        self.btn_clear_all.setCursor(Qt.PointingHandCursor)
        self.btn_clear_all.setStyleSheet("""
            QPushButton {
                background-color: #f8fafc;
                color: #64748b;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
                padding: 6px 8px;
                font-size: 10pt;
            }
            QPushButton:hover { background-color: #f1f5f9; color: #0f172a; }
        """)
        self.btn_clear_all.clicked.connect(self._on_clear_all_zones)
        tools_layout.addWidget(self.btn_clear_all)

        tools_layout.addStretch()
        left_layout.addLayout(tools_layout)

        # MultiZone Canvas
        self.canvas = MultiZoneCanvasWidget(self)
        self.canvas.zoneSelected.connect(self._on_canvas_zone_selected)
        self.canvas.zonesChanged.connect(self._on_canvas_zones_changed)
        self.canvas.anchorRefPicked.connect(self._on_anchor_ref_picked)
        left_layout.addWidget(self.canvas, 1)

        # Bottom Info Bar for Canvas
        self.lbl_canvas_status = QtWidgets.QLabel("💡 Mẹo: Kéo chuột trên canvas để vẽ vùng mới. Bấm vào vùng để di chuyển hoặc kéo 8 điểm góc để co giãn.")
        self.lbl_canvas_status.setStyleSheet("font-size: 10pt; color: #64748b;")
        left_layout.addWidget(self.lbl_canvas_status)

        body_layout.addWidget(left_box, 5)

        # ------------------- CỘT PHẢI: Danh Sách Vùng & Cấu Hình PLC -------------------
        right_scroll = QtWidgets.QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        right_scroll.setMinimumWidth(680)

        right_widget = QtWidgets.QWidget()
        right_widget.setMinimumWidth(660)
        right_layout = QtWidgets.QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        # 1. Định danh tác vụ
        grp_info = QtWidgets.QGroupBox("📋 1. Định Danh Tác Vụ")
        grp_info.setStyleSheet(left_box.styleSheet())
        layout_info = QtWidgets.QFormLayout(grp_info)
        layout_info.setSpacing(8)

        self.txt_task_name = QtWidgets.QLineEdit()
        self.txt_task_name.setPlaceholderText(f"Ví dụ: Kiem_Tra_ROI_Model_{self.model_id}")
        layout_info.addRow("Tên Task:", self.txt_task_name)

        self.chk_task_enabled = QtWidgets.QCheckBox("Enable [✓]")
        self.chk_task_enabled.setChecked(True)
        layout_info.addRow("Trạng Thái:", self.chk_task_enabled)

        right_layout.addWidget(grp_info)

        # 1B. Phạm vi áp dụng riêng (Task - Model / Task - Shot)
        grp_scope = QtWidgets.QGroupBox("🎯 Phạm Vi Áp Dụng (Task - Model / Task - Shot)")
        grp_scope.setStyleSheet(left_box.styleSheet())
        layout_scope = QtWidgets.QVBoxLayout(grp_scope)
        layout_scope.setContentsMargins(10, 12, 10, 10)
        layout_scope.setSpacing(6)
        from module_3.task_shot_scope_widget import TaskShotScopeWidget, resolve_camera_max_shots
        _cam_max_shots = resolve_camera_max_shots(self.cursor, self.camera_id, min_default=4)
        self.shot_scope_widget = TaskShotScopeWidget(max_shots=_cam_max_shots, parent=grp_scope)
        layout_scope.addWidget(self.shot_scope_widget)
        right_layout.addWidget(grp_scope)

        # 2. Danh sách các vùng ROI & Tên vùng (luôn dùng được kể cả khi chỉ Highlight)
        self.grp_zone_list = QtWidgets.QGroupBox("📋 2. Danh Sách Vùng ROI")
        self.grp_zone_list.setStyleSheet(left_box.styleSheet())
        layout_zlist = QtWidgets.QFormLayout(self.grp_zone_list)
        layout_zlist.setSpacing(8)

        # Bảng danh sách các vùng
        self.table_zones = QtWidgets.QTableWidget(0, 5)
        self.table_zones.setHorizontalHeaderLabels(["Tên Vùng", "Loại Vùng", "Nhãn Áp Dụng", "Bám Nhãn", "Tọa Độ"])
        self.table_zones.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table_zones.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table_zones.setAlternatingRowColors(True)
        self.table_zones.verticalHeader().setVisible(False)
        self.table_zones.verticalHeader().setDefaultSectionSize(28)
        self.table_zones.setFixedHeight(140)
        self.table_zones.setMinimumWidth(650)

        header_tz = self.table_zones.horizontalHeader()
        header_tz.setDefaultAlignment(Qt.AlignCenter)
        header_tz.setMinimumSectionSize(90)
        header_tz.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        header_tz.setSectionResizeMode(1, QtWidgets.QHeaderView.Interactive)
        header_tz.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
        header_tz.setSectionResizeMode(3, QtWidgets.QHeaderView.Interactive)
        header_tz.setSectionResizeMode(4, QtWidgets.QHeaderView.Interactive)
        self.table_zones.setColumnWidth(0, 130)
        self.table_zones.setColumnWidth(1, 145)
        self.table_zones.setColumnWidth(2, 120)
        self.table_zones.setColumnWidth(3, 115)
        self.table_zones.setColumnWidth(4, 160)

        self.table_zones.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f8fafc;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                gridline-color: #e2e8f0;
                font-size: 10pt;
                color: #0f172a;
            }
            QTableWidget::item {
                padding: 4px 10px;
                border: none;
            }
            QTableWidget::item:selected {
                background-color: #e0f2fe;
                color: #0369a1;
                font-weight: 600;
            }
            QHeaderView::section {
                background-color: #f1f5f9;
                color: #334155;
                font-weight: 700;
                font-size: 10pt;
                padding: 6px 10px;
                border: none;
                border-right: 1px solid #cbd5e1;
                border-bottom: 1px solid #cbd5e1;
            }
        """)
        self.table_zones.itemSelectionChanged.connect(self._on_table_zone_selection_changed)
        layout_zlist.addRow(self.table_zones)

        self.txt_zone_name = QtWidgets.QLineEdit()
        self.txt_zone_name.textChanged.connect(self._on_zone_field_changed)
        layout_zlist.addRow("Tên Vùng:", self.txt_zone_name)

        right_layout.addWidget(self.grp_zone_list)

        # 3. GroupBox phía trên (Checkable): Điều kiện kiểm tra vùng ROI (Bỏ tích = Chỉ Highlight vùng quan tâm)
        self.grp_zone_rules = QtWidgets.QGroupBox("⚙️ 3. Thiết Định Cấu Hình ROI")
        self.grp_zone_rules.setCheckable(True)
        self.grp_zone_rules.setChecked(True)
        self.grp_zone_rules.setStyleSheet(left_box.styleSheet())
        self.grp_zone_rules.toggled.connect(self._on_rule_enabled_toggled)
        layout_zd = QtWidgets.QFormLayout(self.grp_zone_rules)
        layout_zd.setSpacing(8)

        self.combo_zone_type = QtWidgets.QComboBox()
        self.combo_zone_type.addItems([
            "🟢 INSPECTION",
            "🔴 EXCLUSION",
            "🔵 PRESENCE"
        ])
        self.combo_zone_type.currentIndexChanged.connect(self._on_zone_type_changed)
        layout_zd.addRow("Kiểu Vùng:", self.combo_zone_type)

        self.combo_zone_label = QtWidgets.QComboBox()
        self.combo_zone_label.setEditable(True)
        self.combo_zone_label.addItem("ALL (Tất cả nhãn)")
        for lbl in self.available_labels:
            self.combo_zone_label.addItem(lbl)
        self.combo_zone_label.currentTextChanged.connect(self._on_zone_field_changed)
        layout_zd.addRow("Nhãn Chỉ Định:", self.combo_zone_label)

        self.combo_position_mode = QtWidgets.QComboBox()
        self.combo_position_mode.addItem("🎯 Tâm nhãn (Center X, Center Y)", "CENTER")
        self.combo_position_mode.addItem("📐 Cạnh nhãn (Bất kỳ cạnh nào nằm trong ROI)", "EDGE")
        self.combo_position_mode.addItem("⬅️ Cạnh trái (X_MIN nằm trong ROI)", "EDGE_LEFT")
        self.combo_position_mode.addItem("➡️ Cạnh phải (X_MAX nằm trong ROI)", "EDGE_RIGHT")
        self.combo_position_mode.addItem("⬆️ Cạnh trên (Y_MIN nằm trong ROI)", "EDGE_TOP")
        self.combo_position_mode.addItem("⬇️ Cạnh dưới (Y_MAX nằm trong ROI)", "EDGE_BOTTOM")
        self.combo_position_mode.setToolTip(
            "Chỉ áp dụng cho vùng INSPECTION:\n"
            "- Tâm nhãn: Tâm (Center X, Center Y) nằm trong ROI là NG.\n"
            "- Cạnh nhãn: Chỉ cần tọa độ cạnh nằm trong ROI là NG, ngoài ROI là OK."
        )
        self.combo_position_mode.currentIndexChanged.connect(self._on_position_mode_changed)
        layout_zd.addRow("Kiểu Vị Trí (ROI):", self.combo_position_mode)

        # Điều kiện kích thước Width / Height độc lập cho từng vùng INSPECTION
        self.chk_size_filter = QtWidgets.QCheckBox("📏 Bật điều kiện kích thước (Width / Height)")
        self.chk_size_filter.setStyleSheet("font-weight: 600; color: #0f172a;")
        self.chk_size_filter.setToolTip(
            "Chỉ áp dụng cho vùng INSPECTION:\n"
            "Thiết lập ngưỡng Width / Height (pixel) độc lập cho từng vùng ROI.\n"
            "Nguyên tắc NG luôn win: trong 1 vùng nếu có nhiều nhãn, chỉ cần 1 nhãn NG ⇒ vùng NG."
        )
        self.chk_size_filter.toggled.connect(self._on_size_filter_changed)
        layout_zd.addRow("Lọc Kích Thước:", self.chk_size_filter)

        self.size_filter_panel = QtWidgets.QFrame()
        self.size_filter_panel.setStyleSheet(
            "QFrame { background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; }"
        )
        size_panel_layout = QtWidgets.QVBoxLayout(self.size_filter_panel)
        size_panel_layout.setContentsMargins(8, 6, 8, 6)
        size_panel_layout.setSpacing(6)

        _size_ops = [
            ("Lớn hơn (>)", ">"),
            ("Lớn hơn hoặc bằng (>=)", ">="),
            ("Bé hơn (<)", "<"),
            ("Bé hơn hoặc bằng (<=)", "<="),
            ("Bằng (==)", "=="),
            ("Khác (!=)", "!="),
        ]

        # Hàng Width
        w_row = QtWidgets.QHBoxLayout()
        w_row.setSpacing(6)
        self.chk_size_width = QtWidgets.QCheckBox("Width:")
        self.chk_size_width.setChecked(True)
        self.chk_size_width.setFixedWidth(72)
        self.chk_size_width.toggled.connect(self._on_size_filter_changed)
        self.combo_width_op = QtWidgets.QComboBox()
        for op_lbl, op_val in _size_ops:
            self.combo_width_op.addItem(op_lbl, op_val)
        self.combo_width_op.currentIndexChanged.connect(self._on_size_filter_changed)
        self.spin_width_val = QtWidgets.QSpinBox()
        self.spin_width_val.setRange(0, 20000)
        self.spin_width_val.setSuffix(" px")
        self.spin_width_val.setValue(0)
        self.spin_width_val.setFixedWidth(105)
        self.spin_width_val.valueChanged.connect(self._on_size_filter_changed)
        w_row.addWidget(self.chk_size_width)
        w_row.addWidget(self.combo_width_op, 1)
        w_row.addWidget(self.spin_width_val)
        size_panel_layout.addLayout(w_row)

        # Hàng Height
        h_row = QtWidgets.QHBoxLayout()
        h_row.setSpacing(6)
        self.chk_size_height = QtWidgets.QCheckBox("Height:")
        self.chk_size_height.setChecked(True)
        self.chk_size_height.setFixedWidth(72)
        self.chk_size_height.toggled.connect(self._on_size_filter_changed)
        self.combo_height_op = QtWidgets.QComboBox()
        for op_lbl, op_val in _size_ops:
            self.combo_height_op.addItem(op_lbl, op_val)
        self.combo_height_op.currentIndexChanged.connect(self._on_size_filter_changed)
        self.spin_height_val = QtWidgets.QSpinBox()
        self.spin_height_val.setRange(0, 20000)
        self.spin_height_val.setSuffix(" px")
        self.spin_height_val.setValue(0)
        self.spin_height_val.setFixedWidth(105)
        self.spin_height_val.valueChanged.connect(self._on_size_filter_changed)
        h_row.addWidget(self.chk_size_height)
        h_row.addWidget(self.combo_height_op, 1)
        h_row.addWidget(self.spin_height_val)
        size_panel_layout.addLayout(h_row)

        # Hàng Kết hợp AND / OR
        logic_row = QtWidgets.QHBoxLayout()
        logic_row.setSpacing(6)
        lbl_logic = QtWidgets.QLabel("Kết hợp W & H:")
        lbl_logic.setStyleSheet("border: none; color: #334155;")
        self.combo_size_logic = QtWidgets.QComboBox()
        self.combo_size_logic.addItem("VÀ (AND — Thỏa đồng thời cả Width và Height)", "AND")
        self.combo_size_logic.addItem("HOẶC (OR — Chỉ cần thỏa Width hoặc Height)", "OR")
        self.combo_size_logic.currentIndexChanged.connect(self._on_size_filter_changed)
        logic_row.addWidget(lbl_logic)
        logic_row.addWidget(self.combo_size_logic, 1)
        size_panel_layout.addLayout(logic_row)

        self.size_filter_panel.setVisible(False)
        layout_zd.addRow("", self.size_filter_panel)

        self.combo_exclusion_scope = QtWidgets.QComboBox()
        self.combo_exclusion_scope.addItem("🔴 Bỏ qua đối tượng BÊN TRONG vùng ROI ", "INSIDE")
        self.combo_exclusion_scope.addItem("🟣 Bỏ qua đối tượng BÊN NGOÀI vùng ROI ", "OUTSIDE")
        self.combo_exclusion_scope.setToolTip(
            "Chỉ áp dụng cho vùng EXCLUSION:\n"
            "- Bên trong ROI: Bỏ qua mọi đối tượng nằm TRONG vùng ROI.\n"
            "- Bên ngoài ROI: Bỏ qua mọi đối tượng nằm NGOÀI vùng ROI, đối tượng kiểm tra Parameters / Task đánh giá bình thường."
        )
        self.combo_exclusion_scope.currentIndexChanged.connect(self._on_exclusion_scope_changed)
        layout_zd.addRow("Phạm Vi Bỏ Qua:", self.combo_exclusion_scope)

        self.combo_target_role = QtWidgets.QComboBox()
        self.combo_target_role.addItem("🟢 LABEL OK", "OK_LABEL")
        self.combo_target_role.addItem("🔴 LABEL NG", "NG_LABEL")
        self.combo_target_role.setToolTip(
            "Áp dụng cho vùng PRESENCE và vùng INSPECTION khi bật Lọc Kích Thước:\n"
            "- LABEL OK (Nhãn linh kiện): Với INSPECTION lọc kích thước (Phán định = OK), không có đối tượng trong vùng ⇒ NG (thiếu linh kiện).\n"
            "- LABEL NG (Nhãn lỗi, VD: bui_chi): Với INSPECTION lọc kích thước, không có đối tượng trong vùng ⇒ OK (sạch lỗi); chỉ khi có đối tượng mới xét W/H."
        )
        self.combo_target_role.currentIndexChanged.connect(self._on_presence_rule_changed)
        layout_zd.addRow("Loại Đối Tượng:", self.combo_target_role)

        self.combo_count_operator = QtWidgets.QComboBox()
        self.combo_count_operator.addItem("Khác (!=)", "!=")
        self.combo_count_operator.addItem("Bằng (==)", "==")
        self.combo_count_operator.addItem("Lớn hơn (>)", ">")
        self.combo_count_operator.addItem("Bé hơn (<)", "<")
        self.combo_count_operator.addItem("Lớn hơn hoặc bằng (>=)", ">=")
        self.combo_count_operator.addItem("Bé hơn hoặc bằng (<=)", "<=")
        self.combo_count_operator.setToolTip(
            "Toán tử so sánh số lượng đếm được trong vùng ROI với 'Số lượng chỉ định'.\n"
            "Kết quả khi thỏa điều kiện (OK hay NG) phụ thuộc vào mục 'Phán định' bên dưới."
        )
        self.combo_count_operator.currentIndexChanged.connect(self._on_presence_rule_changed)
        layout_zd.addRow("Toán tử:", self.combo_count_operator)

        self.spin_min_count = QtWidgets.QSpinBox()
        self.spin_min_count.setRange(0, 1000)
        self.spin_min_count.setValue(1)
        self.spin_min_count.valueChanged.connect(self._on_presence_rule_changed)
        layout_zd.addRow("Số lượng chỉ định:", self.spin_min_count)

        self.combo_judgment = QtWidgets.QComboBox()
        self.combo_judgment.addItem("🔴 Đánh giá NG (Thỏa điều kiện ⇒ NG)", "NG")
        self.combo_judgment.addItem("🟢 Đánh giá OK (Thỏa điều kiện ⇒ OK)", "OK")
        self.combo_judgment.setToolTip(
            "Tùy chỉnh kết quả phán định khi điều kiện ROI thỏa mãn:\n"
            "- Đánh giá NG: Thỏa điều kiện ⇒ NG, ngược lại ⇒ OK (mặc định).\n"
            "- Đánh giá OK: Thỏa điều kiện ⇒ OK, ngược lại ⇒ NG."
        )
        self.combo_judgment.currentIndexChanged.connect(self._on_presence_rule_changed)
        layout_zd.addRow("Phán định:", self.combo_judgment)

        self.lbl_zone_hint = QtWidgets.QLabel()
        self.lbl_zone_hint.setWordWrap(True)
        self.lbl_zone_hint.setStyleSheet("""
            background-color: #f8fafc;
            border-left: 3px solid #10b981;
            color: #334155;
            padding: 6px 8px;
            font-size: 10pt;
            border-radius: 0 4px 4px 0;
        """)
        layout_zd.addRow(self.lbl_zone_hint)

        right_layout.addWidget(self.grp_zone_rules)

        # 4. GroupBox phía dưới (riêng biệt): Chế độ định vị, Nhãn định vị & Kiểu bám tọa độ
        self.grp_zone_follow = QtWidgets.QGroupBox("🎯 4.ROI Follow Label")
        self.grp_zone_follow.setStyleSheet(left_box.styleSheet())
        layout_follow = QtWidgets.QFormLayout(self.grp_zone_follow)
        layout_follow.setSpacing(8)

        self.chk_follow_label = QtWidgets.QCheckBox("🎯 Khớp nhãn định vị.")
        self.chk_follow_label.setStyleSheet("font-weight: 600; color: #0f172a;")
        self.chk_follow_label.toggled.connect(self._on_follow_label_toggled)
        layout_follow.addRow("Chế Độ Định Vị:", self.chk_follow_label)

        self.combo_anchor_label = QtWidgets.QComboBox()
        self.combo_anchor_label.setEditable(True)
        for lbl in self.available_labels:
            self.combo_anchor_label.addItem(lbl)
        self.combo_anchor_label.currentTextChanged.connect(self._on_zone_field_changed)
        layout_follow.addRow("Nhãn Định Vị (Anchor):", self.combo_anchor_label)

        self.combo_follow_mode = QtWidgets.QComboBox()
        self.combo_follow_mode.addItem("Tâm nhãn (Trùng tâm với nhãn)", "CENTER")
        self.combo_follow_mode.addItem("Khớp khung Bounding Box Label", "BBOX")
        self.combo_follow_mode.addItem("Giữ khoảng cách tương đối (Offset từ tâm nhãn)", "OFFSET")
        self.combo_follow_mode.currentIndexChanged.connect(self._on_follow_mode_changed)
        layout_follow.addRow("Kiểu Khớp Tọa Độ:", self.combo_follow_mode)

        offset_spin_layout = QtWidgets.QHBoxLayout()
        self.spin_offset_dx = QtWidgets.QDoubleSpinBox()
        self.spin_offset_dx.setRange(-1.0, 1.0)
        self.spin_offset_dx.setDecimals(4)
        self.spin_offset_dx.setSingleStep(0.005)
        self.spin_offset_dx.setPrefix("ΔX: ")
        self.spin_offset_dx.setToolTip("Khoảng cách ngang tương đối (Tâm ROI - Tâm nhãn định vị), chuẩn hóa 0..1")
        self.spin_offset_dx.valueChanged.connect(self._on_offset_spin_changed)

        self.spin_offset_dy = QtWidgets.QDoubleSpinBox()
        self.spin_offset_dy.setRange(-1.0, 1.0)
        self.spin_offset_dy.setDecimals(4)
        self.spin_offset_dy.setSingleStep(0.005)
        self.spin_offset_dy.setPrefix("ΔY: ")
        self.spin_offset_dy.setToolTip("Khoảng cách dọc tương đối (Tâm ROI - Tâm nhãn định vị), chuẩn hóa 0..1")
        self.spin_offset_dy.valueChanged.connect(self._on_offset_spin_changed)

        offset_spin_layout.addWidget(self.spin_offset_dx)
        offset_spin_layout.addWidget(self.spin_offset_dy)
        layout_follow.addRow("Khoảng Cách (Offset):", offset_spin_layout)

        offset_btn_layout = QtWidgets.QHBoxLayout()
        self.btn_pick_anchor_ref = QtWidgets.QPushButton("📍 Chấm Tâm Nhãn Mẫu")
        self.btn_pick_anchor_ref.setCheckable(True)
        self.btn_pick_anchor_ref.setCursor(Qt.PointingHandCursor)
        self.btn_pick_anchor_ref.setStyleSheet("""
            QPushButton {
                background-color: #fef3c7;
                color: #92400e;
                border: 1px solid #fcd34d;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: 600;
            }
            QPushButton:checked {
                background-color: #f59e0b;
                color: #ffffff;
                border: 1px solid #d97706;
            }
            QPushButton:disabled {
                background-color: #f1f5f9;
                color: #94a3b8;
                border: 1px solid #e2e8f0;
            }
        """)
        self.btn_pick_anchor_ref.toggled.connect(self._on_pick_anchor_toggled)
        offset_btn_layout.addWidget(self.btn_pick_anchor_ref)

        self.btn_auto_detect_anchor = QtWidgets.QPushButton("🤖 Tự Detect Tâm Nhãn")
        self.btn_auto_detect_anchor.setCursor(Qt.PointingHandCursor)
        self.btn_auto_detect_anchor.setStyleSheet("""
            QPushButton {
                background-color: #e0f2fe;
                color: #0369a1;
                border: 1px solid #7dd3fc;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #bae6fd; }
            QPushButton:disabled {
                background-color: #f1f5f9;
                color: #94a3b8;
                border: 1px solid #e2e8f0;
            }
        """)
        self.btn_auto_detect_anchor.clicked.connect(self._on_auto_detect_anchor_ref)
        offset_btn_layout.addWidget(self.btn_auto_detect_anchor)
        layout_follow.addRow("Lấy Tâm Mẫu:", offset_btn_layout)

        self.lbl_follow_hint = QtWidgets.QLabel()
        self.lbl_follow_hint.setWordWrap(True)
        self.lbl_follow_hint.setStyleSheet(
            "background-color: #fffbeb; border-left: 3px solid #f59e0b; "
            "color: #334155; padding: 5px 8px; font-size: 9.5pt; border-radius: 0 4px 4px 0;"
        )
        layout_follow.addRow(self.lbl_follow_hint)

        right_layout.addWidget(self.grp_zone_follow)

        # 5. Cấu hình thanh ghi PLC
        grp_plc = QtWidgets.QGroupBox("🔌 5. Tín Hiệu Thanh Ghi PLC")
        grp_plc.setStyleSheet(left_box.styleSheet())
        layout_plc = QtWidgets.QFormLayout(grp_plc)
        layout_plc.setSpacing(8)

        self.txt_plc_register = QtWidgets.QLineEdit()
        self.txt_plc_register.setPlaceholderText("Để trống nếu không gửi")
        layout_plc.addRow("Thanh ghi PLC:", self.txt_plc_register)

        self.spin_plc_state = QtWidgets.QSpinBox()
        self.spin_plc_state.setRange(-32768, 65535)
        self.spin_plc_state.setValue(1)
        layout_plc.addRow("Value State:", self.spin_plc_state)

        plc_val_layout = QtWidgets.QHBoxLayout()
        self.spin_plc_ok = QtWidgets.QSpinBox()
        self.spin_plc_ok.setRange(-32768, 65535)
        self.spin_plc_ok.setValue(1)
        plc_val_layout.addWidget(QtWidgets.QLabel("Value OK:"))
        plc_val_layout.addWidget(self.spin_plc_ok)

        self.spin_plc_ng = QtWidgets.QSpinBox()
        self.spin_plc_ng.setRange(-32768, 65535)
        self.spin_plc_ng.setValue(0)
        plc_val_layout.addWidget(QtWidgets.QLabel("Value NG:"))
        plc_val_layout.addWidget(self.spin_plc_ng)
        layout_plc.addRow("Giá trị gửi PLC:", plc_val_layout)

        self.combo_action_fail = QtWidgets.QComboBox()
        self.combo_action_fail.addItems(["NG", "WARNING", "IGNORE"])
        layout_plc.addRow("Phán Định:", self.combo_action_fail)

        self.txt_description = QtWidgets.QLineEdit()
        self.txt_description.setPlaceholderText("Ghi chú...")
        layout_plc.addRow("Mô tả:", self.txt_description)

        right_layout.addWidget(grp_plc)
        right_layout.addStretch()

        right_scroll.setWidget(right_widget)
        body_layout.addWidget(right_scroll, 5)

        main_layout.addLayout(body_layout)

        # Bottom Buttons Bar
        bottom_layout = QtWidgets.QHBoxLayout()
        lbl_guide = QtWidgets.QLabel("💡 Gợi ý: Mỗi tab Model đại diện cho một góc chụp riêng. Cấu hình ROI sẽ chỉ áp dụng cho riêng Model này.")
        lbl_guide.setStyleSheet("color: #64748b; font-size: 10pt;")
        bottom_layout.addWidget(lbl_guide)

        bottom_layout.addStretch()

        self.btn_cancel = QtWidgets.QPushButton("Hủy Bỏ")
        self.btn_cancel.setFixedSize(110, 36)
        self.btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #f1f5f9;
                color: #475569;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                font-weight: 600;
                font-size: 10pt;
            }
            QPushButton:hover { background-color: #e2e8f0; color: #0f172a; }
        """)
        self.btn_cancel.clicked.connect(self.reject)
        bottom_layout.addWidget(self.btn_cancel)

        self.btn_save = QtWidgets.QPushButton("💾 Lưu Cấu Hình")
        self.btn_save.setFixedSize(140, 36)
        self.btn_save.setStyleSheet("""
            QPushButton {
                background-color: #0284c7;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                font-weight: bold;
                font-size: 10pt;
            }
            QPushButton:hover { background-color: #0369a1; }
        """)
        self.btn_save.clicked.connect(self._on_save_config)
        bottom_layout.addWidget(self.btn_save)

        main_layout.addLayout(bottom_layout)

    # ----------------------- TẢI DỮ LIỆU & ĐỒNG BỘ FORM -----------------------
    def _load_data_to_form(self):
        self._updating_form = True

        # Basic Info
        tname = self.task_data.get('task_name') or f"ROI_Inspection_Model_{self.model_id}"
        self.txt_task_name.setText(tname)
        self.chk_task_enabled.setChecked(bool(self.task_data.get('enabled', True)))
        if hasattr(self, 'shot_scope_widget'):
            self.shot_scope_widget.set_apply_shots(self.task_data.get('apply_shots', ''))

        # PLC
        self.txt_plc_register.setText(str(self.task_data.get('assign_register') or ''))
        v_state = self.task_data.get('value_state', self.task_data.get('Value_State', 1))
        self.spin_plc_state.setValue(int(v_state if v_state is not None else 1))

        v_ok = self.task_data.get('value_bit_on', self.task_data.get('value_ok', self.task_data.get('Value_OK', 1)))
        self.spin_plc_ok.setValue(int(v_ok if v_ok is not None else 1))

        v_ng = self.task_data.get('value_bit_off', self.task_data.get('value_ng', self.task_data.get('Value_NG', 0)))
        self.spin_plc_ng.setValue(int(v_ng if v_ng is not None else 0))

        act_fail = self.task_data.get('action_on_fail', 'NG')
        idx_act = self.combo_action_fail.findText(act_fail)
        if idx_act >= 0:
            self.combo_action_fail.setCurrentIndex(idx_act)

        self.txt_description.setText(str(self.rule_data.get('description', '') or ''))

        # Load Zones
        zones = self.rule_data.get('zones', [])
        if not zones:
            # Vùng mặc định mẫu nếu task mới hoàn toàn
            zones = [{
                'id': uuid.uuid4().hex[:6],
                'name': 'Vùng Kiểm Tra 1',
                'rule_enabled': True,
                'zone_type': 'INSPECTION',
                'rect': [0.1, 0.1, 0.6, 0.6],
                'target_label': 'ALL',
                'position_mode': 'CENTER',
                'exclusion_scope': 'INSIDE',
                'min_count': 0,
                'target_count': 0,
                'count_operator': '<',
                'target_role': 'OK_LABEL',
                'condition_true_result': 'NG',
                'size_filter_enabled': False,
                'width_enabled': True,
                'width_op': '>',
                'width_val': 0,
                'height_enabled': True,
                'height_op': '>',
                'height_val': 0,
                'size_logic': 'AND',
                'follow_label_enabled': False,
                'anchor_label': self.available_labels[0] if self.available_labels else '',
                'follow_mode': 'CENTER'
            }]
        self.canvas.set_zones(zones)
        self._updating_form = False

        self._refresh_zones_table()
        self._update_zone_detail_fields(self.canvas.selected_idx)

    def _refresh_zones_table(self):
        """Cập nhật lại bảng danh sách các vùng."""
        zones = self.canvas.get_zones()
        self.table_zones.blockSignals(True)
        self.table_zones.setRowCount(len(zones))
        for row, z in enumerate(zones):
            item_name = QtWidgets.QTableWidgetItem(z.get('name', ''))
            item_name.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)

            rule_en = bool(z.get('rule_enabled', True))
            z_type = z.get('zone_type', 'INSPECTION')
            if not rule_en:
                type_display = "✨ HIGHLIGHT"
            elif z_type == 'INSPECTION':
                pos_mode = str(z.get('position_mode') or 'CENTER').upper()
                pos_short_map = {
                    'CENTER': 'Tâm',
                    'EDGE': 'Cạnh',
                    'EDGE_LEFT': 'Cạnh trái',
                    'EDGE_RIGHT': 'Cạnh phải',
                    'EDGE_TOP': 'Cạnh trên',
                    'EDGE_BOTTOM': 'Cạnh dưới',
                }
                j_res = str(z.get('condition_true_result') or 'NG').strip().upper()
                sz_en = bool(z.get('size_filter_enabled', False)) and (bool(z.get('width_enabled', True)) or bool(z.get('height_enabled', True)))
                if sz_en:
                    sz_parts = []
                    if bool(z.get('width_enabled', True)):
                        sz_parts.append(f"W{z.get('width_op', '>')}{int(round(float(z.get('width_val', 0) or 0)))}")
                    if bool(z.get('height_enabled', True)):
                        sz_parts.append(f"H{z.get('height_op', '>')}{int(round(float(z.get('height_val', 0) or 0)))}")
                    sz_join = " & " if str(z.get('size_logic') or 'AND').upper() == 'AND' else " | "
                    role_short_sz = "NG" if str(z.get('target_role') or 'OK_LABEL').strip().upper() == 'NG_LABEL' else "OK"
                    type_display = f"🟢 INSPECT ({role_short_sz} | {pos_short_map.get(pos_mode, 'Tâm')} | {sz_join.join(sz_parts)} ⇒{j_res})"
                else:
                    j_sfx = " | ⇒OK" if j_res == 'OK' else ""
                    type_display = f"🟢 INSPECTION ({pos_short_map.get(pos_mode, 'Tâm')}{j_sfx})"
            elif z_type == 'EXCLUSION':
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                type_display = "🟣 EXCLUSION (Ngoài)" if ex_scope == 'OUTSIDE' else "🔴 EXCLUSION (Trong)"
            elif z_type == 'PRESENCE':
                t_cnt = int(z.get('target_count', z.get('min_count', 1)))
                c_op = str(z.get('count_operator') or '<').strip()
                t_role = str(z.get('target_role') or 'OK_LABEL').strip().upper()
                j_res = str(z.get('condition_true_result') or 'NG').strip().upper()
                role_short = "NG" if t_role == 'NG_LABEL' else "OK"
                type_display = f"🔵 PRESENCE ({role_short} | {c_op}{t_cnt} ⇒{j_res})"
            else:
                type_display = str(z_type)
            item_type = QtWidgets.QTableWidgetItem(type_display)
            item_type.setTextAlignment(Qt.AlignCenter)

            lbl_display = "— (Chỉ Highlight)" if not rule_en else str(z.get('target_label', 'ALL'))
            item_lbl = QtWidgets.QTableWidgetItem(lbl_display)
            item_lbl.setTextAlignment(Qt.AlignCenter)

            is_follow = bool(z.get('follow_label_enabled', False))
            anchor = str(z.get('anchor_label') or '')
            f_mode = str(z.get('follow_mode') or 'CENTER').upper()
            mode_suffix = " (Offset)" if f_mode == 'OFFSET' else (" (BBox)" if f_mode == 'BBOX' else "")
            follow_text = f"🎯 {anchor}{mode_suffix}" if is_follow and anchor else (f"🎯 Có{mode_suffix}" if is_follow else "— Cố định")
            item_follow = QtWidgets.QTableWidgetItem(follow_text)
            item_follow.setTextAlignment(Qt.AlignCenter)

            rect = z.get('rect', [0, 0, 1, 1])
            coord_str = f"[{rect[0]:.2f}, {rect[1]:.2f}, {rect[2]:.2f}, {rect[3]:.2f}]"
            item_coord = QtWidgets.QTableWidgetItem(coord_str)
            item_coord.setTextAlignment(Qt.AlignCenter)

            self.table_zones.setItem(row, 0, item_name)
            self.table_zones.setItem(row, 1, item_type)
            self.table_zones.setItem(row, 2, item_lbl)
            self.table_zones.setItem(row, 3, item_follow)
            self.table_zones.setItem(row, 4, item_coord)

        if 0 <= self.canvas.selected_idx < len(zones):
            self.table_zones.selectRow(self.canvas.selected_idx)
        else:
            self.table_zones.clearSelection()
        self.table_zones.blockSignals(False)

    def _update_zone_detail_fields(self, index: int):
        """Cập nhật dữ liệu vào các control chi tiết của vùng được chọn."""
        zones = self.canvas.get_zones()
        if index < 0 or index >= len(zones):
            # Không chọn vùng nào
            if self.btn_pick_anchor_ref.isChecked():
                self.btn_pick_anchor_ref.setChecked(False)
            self.canvas.set_pick_anchor_mode(False)
            self.txt_zone_name.setEnabled(False)
            self.grp_zone_rules.setEnabled(False)
            self.grp_zone_follow.setEnabled(False)
            self.txt_zone_name.setText("")
            self.lbl_zone_hint.setText("Chưa chọn vùng ROI nào. Hãy kéo chuột trên canvas để vẽ vùng mới hoặc bấm chọn một vùng.")
            return

        self._updating_form = True
        z = zones[index]
        self.txt_zone_name.setEnabled(True)
        self.grp_zone_rules.setEnabled(True)
        self.grp_zone_follow.setEnabled(True)

        rule_en = bool(z.get('rule_enabled', True))
        self.grp_zone_rules.setChecked(rule_en)

        self.txt_zone_name.setText(z.get('name', ''))

        z_type = z.get('zone_type', 'INSPECTION').upper()
        if z_type == 'EXCLUSION':
            self.combo_zone_type.setCurrentIndex(1)
        elif z_type == 'PRESENCE':
            self.combo_zone_type.setCurrentIndex(2)
        else:
            self.combo_zone_type.setCurrentIndex(0)

        # Label
        target_lbl = z.get('target_label', 'ALL')
        idx_lbl = self.combo_zone_label.findText(target_lbl)
        if idx_lbl >= 0:
            self.combo_zone_label.setCurrentIndex(idx_lbl)
        else:
            self.combo_zone_label.setEditText(target_lbl)

        # Position Mode (Tâm / Cạnh cho INSPECTION)
        pos_mode = str(z.get('position_mode') or 'CENTER').upper()
        idx_pos = self.combo_position_mode.findData(pos_mode)
        self.combo_position_mode.setCurrentIndex(idx_pos if idx_pos >= 0 else 0)

        # Size Filter (Width / Height độc lập cho từng vùng INSPECTION)
        self.chk_size_filter.setChecked(bool(z.get('size_filter_enabled', False)))
        self.chk_size_width.setChecked(bool(z.get('width_enabled', True)))
        w_op = str(z.get('width_op') or '>').strip()
        if w_op == '=':
            w_op = '=='
        idx_wop = self.combo_width_op.findData(w_op)
        self.combo_width_op.setCurrentIndex(idx_wop if idx_wop >= 0 else 0)
        self.spin_width_val.setValue(int(round(float(z.get('width_val', 0) or 0))))

        self.chk_size_height.setChecked(bool(z.get('height_enabled', True)))
        h_op = str(z.get('height_op') or '>').strip()
        if h_op == '=':
            h_op = '=='
        idx_hop = self.combo_height_op.findData(h_op)
        self.combo_height_op.setCurrentIndex(idx_hop if idx_hop >= 0 else 0)
        self.spin_height_val.setValue(int(round(float(z.get('height_val', 0) or 0))))

        sz_logic = str(z.get('size_logic') or 'AND').strip().upper()
        idx_szl = self.combo_size_logic.findData(sz_logic)
        self.combo_size_logic.setCurrentIndex(idx_szl if idx_szl >= 0 else 0)

        # Exclusion Scope (Bên trong / Bên ngoài ROI cho EXCLUSION)
        ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
        idx_ex = self.combo_exclusion_scope.findData(ex_scope)
        self.combo_exclusion_scope.setCurrentIndex(idx_ex if idx_ex >= 0 else 0)

        # Presence Target Role & Count Operator & Target Count
        t_role = str(z.get('target_role') or 'OK_LABEL').strip().upper()
        idx_role = self.combo_target_role.findData(t_role)
        self.combo_target_role.setCurrentIndex(idx_role if idx_role >= 0 else 0)

        c_op = str(z.get('count_operator') or '<').strip()
        idx_op = self.combo_count_operator.findData(c_op)
        self.combo_count_operator.setCurrentIndex(idx_op if idx_op >= 0 else 3)

        self.spin_min_count.setValue(int(z.get('target_count', z.get('min_count', 1))))

        # Phán định (Đánh giá NG / Đánh giá OK)
        j_res = str(z.get('condition_true_result') or 'NG').strip().upper()
        idx_j = self.combo_judgment.findData(j_res)
        self.combo_judgment.setCurrentIndex(idx_j if idx_j >= 0 else 0)

        # Follow Label
        is_follow = bool(z.get('follow_label_enabled', False))
        self.chk_follow_label.setEnabled(True)
        self.chk_follow_label.setChecked(is_follow)
        self.combo_anchor_label.setEnabled(is_follow)
        self.combo_follow_mode.setEnabled(is_follow)

        anchor_lbl = str(z.get('anchor_label') or '')
        if not anchor_lbl and self.available_labels:
            anchor_lbl = self.available_labels[0]
        idx_anchor = self.combo_anchor_label.findText(anchor_lbl)
        if idx_anchor >= 0:
            self.combo_anchor_label.setCurrentIndex(idx_anchor)
        else:
            self.combo_anchor_label.setEditText(anchor_lbl)

        f_mode = str(z.get('follow_mode') or 'CENTER').upper()
        idx_mode = self.combo_follow_mode.findData(f_mode)
        if idx_mode >= 0:
            self.combo_follow_mode.setCurrentIndex(idx_mode)
        else:
            self.combo_follow_mode.setCurrentIndex(0)

        self.spin_offset_dx.setValue(float(z.get('offset_dx', 0.0) or 0.0))
        self.spin_offset_dy.setValue(float(z.get('offset_dy', 0.0) or 0.0))
        self._update_follow_offset_controls()

        if rule_en:
            self._on_zone_type_changed(self.combo_zone_type.currentIndex())
        else:
            self._update_size_filter_controls()
            self._update_zone_hint(self.combo_zone_type.currentIndex())
        self._updating_form = False

    def _update_follow_offset_controls(self):
        is_follow = self.chk_follow_label.isChecked()
        f_mode = self.combo_follow_mode.currentData() or 'CENTER'
        is_offset = is_follow and (f_mode == 'OFFSET')

        self.spin_offset_dx.setEnabled(is_offset)
        self.spin_offset_dy.setEnabled(is_offset)
        self.btn_pick_anchor_ref.setEnabled(is_offset)
        self.btn_auto_detect_anchor.setEnabled(is_offset)
        if not is_offset and self.btn_pick_anchor_ref.isChecked():
            self.btn_pick_anchor_ref.setChecked(False)

        if is_offset:
            dx_v = self.spin_offset_dx.value()
            dy_v = self.spin_offset_dy.value()
            self.lbl_follow_hint.setVisible(True)
            self.lbl_follow_hint.setText(
                f"📐 <b>Giữ khoảng cách tương đối (Offset):</b> Bấm <b>'📍 Chấm Tâm Nhãn Mẫu'</b> (hoặc kéo điểm 🎯 vàng trên ảnh) "
                f"vào tâm nhãn <b>'{self.combo_anchor_label.currentText().strip()}'</b>. "
                f"Khi chạy thực tế, tâm ROI sẽ luôn giữ nguyên độ lệch <b>(ΔX={dx_v:+.4f}, ΔY={dy_v:+.4f})</b> so với tâm nhãn."
            )
        else:
            self.lbl_follow_hint.setVisible(False)

    def _on_rule_enabled_toggled(self, checked: bool):
        if checked:
            self._apply_zone_type_control_states(self.combo_zone_type.currentIndex())
        else:
            self._update_size_filter_controls()
        self._update_zone_hint(self.combo_zone_type.currentIndex())
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_follow_label_toggled(self, checked: bool):
        self.combo_anchor_label.setEnabled(checked)
        self.combo_follow_mode.setEnabled(checked)
        self._update_follow_offset_controls()
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_follow_mode_changed(self, _idx: int):
        # Nếu chuyển sang chế độ OFFSET mà chưa có anchor_ref_pos, khởi tạo mặc định tại tâm ROI hiện tại
        if not self._updating_form and (self.combo_follow_mode.currentData() == 'OFFSET'):
            idx = self.canvas.selected_idx
            zones = self.canvas.get_zones()
            if 0 <= idx < len(zones):
                z = zones[idx]
                if not (isinstance(z.get('anchor_ref_pos'), (list, tuple)) and len(z.get('anchor_ref_pos')) == 2):
                    rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
                    roi_cx = (rect[0] + rect[2]) / 2.0
                    roi_cy = (rect[1] + rect[3]) / 2.0
                    dx = float(z.get('offset_dx', 0.0) or 0.0)
                    dy = float(z.get('offset_dy', 0.0) or 0.0)
                    z['anchor_ref_pos'] = [round(max(0.0, min(1.0, roi_cx - dx)), 4), round(max(0.0, min(1.0, roi_cy - dy)), 4)]
        self._update_follow_offset_controls()
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_offset_spin_changed(self, _val: float):
        if self._updating_form:
            return
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if 0 <= idx < len(zones):
            z = zones[idx]
            dx = round(float(self.spin_offset_dx.value()), 4)
            dy = round(float(self.spin_offset_dy.value()), 4)
            z['offset_dx'] = dx
            z['offset_dy'] = dy
            rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
            roi_cx = (rect[0] + rect[2]) / 2.0
            roi_cy = (rect[1] + rect[3]) / 2.0
            z['anchor_ref_pos'] = [round(max(0.0, min(1.0, roi_cx - dx)), 4), round(max(0.0, min(1.0, roi_cy - dy)), 4)]
            self._update_follow_offset_controls()
            self.canvas.update()
            self._refresh_zones_table()

    def _on_pick_anchor_toggled(self, checked: bool):
        self.canvas.set_pick_anchor_mode(checked)

    def _on_anchor_ref_picked(self, dx: float, dy: float):
        self._updating_form = True
        self.btn_pick_anchor_ref.setChecked(False)
        self.spin_offset_dx.setValue(float(dx))
        self.spin_offset_dy.setValue(float(dy))
        self._updating_form = False
        self._update_follow_offset_controls()

    def _on_auto_detect_anchor_ref(self):
        """Tự chạy model đang nạp trên ảnh mẫu để tìm đúng tâm nhãn Anchor và tính khoảng cách (ΔX, ΔY)."""
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if not (0 <= idx < len(zones)):
            return
        if self.canvas.pixmap is None or self.canvas.pixmap.isNull():
            QtWidgets.QMessageBox.information(self, "Chưa có ảnh mẫu", "Vui lòng nhấn '📂 Tải Ảnh Mẫu' trước để tự detect tâm nhãn.")
            return

        anchor_lbl = self.combo_anchor_label.currentText().strip()
        if not anchor_lbl:
            QtWidgets.QMessageBox.warning(self, "Thiếu nhãn định vị", "Vui lòng chọn 'Nhãn Định Vị (Anchor)' trước.")
            return

        # Chuyển QPixmap trên canvas sang ảnh numpy RGB
        qimg = self.canvas.pixmap.toImage().convertToFormat(QImage.Format_RGB888)
        w, h = qimg.width(), qimg.height()
        ptr = qimg.bits()
        ptr.setsize(qimg.byteCount())
        img_rgb = np.array(ptr, dtype=np.uint8).reshape((h, qimg.bytesPerLine()))[:, :w * 3].reshape((h, w, 3)).copy()

        # Tìm model đã load sẵn trong Process_Model cho (camera_id, model_id)
        found_box = None
        try:
            from module_3.handle_option_models import Process_Model
            cam_num = str(self.camera_id).lower().replace("camera-", "").replace("built-in-", "").strip()
            mod_num = str(self.model_id).lower().replace("model-", "").replace("model", "").strip()
            model_obj = None
            for attr in ('dict_loaded_models', 'loaded_models', 'models_cache'):
                store = getattr(Process_Model, attr, None)
                if isinstance(store, dict):
                    for k, v in store.items():
                        if isinstance(k, (tuple, list)) and len(k) >= 2:
                            ck = str(k[0]).lower().replace("camera-", "").replace("built-in-", "").strip()
                            mk = str(k[1]).lower().replace("model-", "").replace("model", "").strip()
                            if ck == cam_num and mk == mod_num and v is not None:
                                model_obj = v
                                break
                    if model_obj is not None:
                        break

            yolo_model = getattr(model_obj, 'model', model_obj) if model_obj is not None else None
            if yolo_model is not None and hasattr(yolo_model, 'predict'):
                # [FIX MÀU RGB -> BGR CHO ULTRALYTICS YOLOv8]
                # `img_rgb` lấy từ QImage.Format_RGB888 đang ở hệ màu RGB, trong khi Ultralytics
                # quy ước np.ndarray đầu vào là BGR (bên trong sẽ flip BGR -> RGB). Cần đổi sang BGR
                # trước khi gọi predict() để model nhận đúng màu gốc như lúc train / yolo_studio.py.
                img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
                results = yolo_model.predict(img_bgr, verbose=False)
                if results and results[0].boxes is not None:
                    r0 = results[0]
                    names = getattr(r0, 'names', None) or getattr(yolo_model, 'names', {})
                    best_conf = -1.0
                    for box in r0.boxes:
                        cid = int(box.cls[0].item())
                        cname = str(names.get(cid, '') if isinstance(names, dict) else names[cid]).strip()
                        conf = float(box.conf[0].item())
                        if cname.lower() == anchor_lbl.lower() and conf > best_conf:
                            best_conf = conf
                            bx1, by1, bx2, by2 = [float(v) for v in box.xyxy[0].tolist()]
                            found_box = (bx1, by1, bx2, by2)
        except Exception as e:
            _log.warning("Auto-detect anchor on sample image failed: %s", e)

        if found_box is None:
            QtWidgets.QMessageBox.information(
                self,
                "Chưa tự detect được nhãn mẫu",
                f"Không tìm thấy nhãn '{anchor_lbl}' từ model hiện có trên ảnh mẫu.\n\n"
                "👉 Bạn có thể nhấn nút '📍 Chấm Tâm Nhãn Mẫu' rồi click trực tiếp vào tâm nhãn trên ảnh (hoặc kéo điểm 🎯 vàng) để lưu khoảng cách chính xác."
            )
            return

        ax_norm = ((found_box[0] + found_box[2]) / 2.0) / max(1.0, float(w))
        ay_norm = ((found_box[1] + found_box[3]) / 2.0) / max(1.0, float(h))
        z = zones[idx]
        z['anchor_ref_pos'] = [round(ax_norm, 4), round(ay_norm, 4)]
        self.canvas._sync_zone_offset_from_rect(z)
        self._on_anchor_ref_picked(z['offset_dx'], z['offset_dy'])
        self.canvas.update()
        self._refresh_zones_table()
        QtWidgets.QMessageBox.information(
            self,
            "Đã xác định tâm nhãn mẫu",
            f"Đã tự động nhận diện tâm nhãn '{anchor_lbl}'!\n"
            f"Khoảng cách tương đối đã lưu: ΔX = {z['offset_dx']:+.4f}, ΔY = {z['offset_dy']:+.4f}."
        )

    def _on_position_mode_changed(self, _idx: int):
        self._update_zone_hint(self.combo_zone_type.currentIndex())
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_exclusion_scope_changed(self, _idx: int):
        self._update_zone_hint(self.combo_zone_type.currentIndex())
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_presence_rule_changed(self, *_args):
        self._update_zone_hint(self.combo_zone_type.currentIndex())
        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_size_filter_changed(self, *_args):
        self._update_size_filter_controls()
        self._update_zone_hint(self.combo_zone_type.currentIndex())
        if not self._updating_form:
            self._on_zone_field_changed()

    def _update_size_filter_controls(self):
        is_inspect = self.grp_zone_rules.isChecked() and (self.combo_zone_type.currentIndex() == 0)
        self.chk_size_filter.setEnabled(is_inspect)
        size_on = is_inspect and self.chk_size_filter.isChecked()
        self.size_filter_panel.setVisible(size_on)
        self.size_filter_panel.setEnabled(size_on)

        # Mở khóa combobox "Loại Đối Tượng" (LABEL OK / LABEL NG) khi INSPECTION bật Lọc Kích Thước
        if is_inspect:
            self.combo_target_role.setEnabled(size_on)

        w_on = size_on and self.chk_size_width.isChecked()
        h_on = size_on and self.chk_size_height.isChecked()
        self.combo_width_op.setEnabled(w_on)
        self.spin_width_val.setEnabled(w_on)
        self.combo_height_op.setEnabled(h_on)
        self.spin_height_val.setEnabled(h_on)
        self.combo_size_logic.setEnabled(w_on and h_on)

    def _apply_zone_type_control_states(self, idx: int):
        if not self.grp_zone_rules.isChecked():
            self.size_filter_panel.setVisible(False)
            return
        self.combo_zone_type.setEnabled(True)
        self.combo_zone_label.setEnabled(True)
        if idx == 0:  # INSPECTION
            self.combo_position_mode.setEnabled(True)
            self.combo_exclusion_scope.setEnabled(False)
            self.combo_target_role.setEnabled(False)
            self.combo_count_operator.setEnabled(False)
            self.spin_min_count.setEnabled(False)
            self.combo_judgment.setEnabled(True)
        elif idx == 1:  # EXCLUSION
            self.combo_position_mode.setEnabled(False)
            self.combo_exclusion_scope.setEnabled(True)
            self.combo_target_role.setEnabled(False)
            self.combo_count_operator.setEnabled(False)
            self.spin_min_count.setEnabled(False)
            self.combo_judgment.setEnabled(False)
        else:  # PRESENCE
            self.combo_position_mode.setEnabled(False)
            self.combo_exclusion_scope.setEnabled(False)
            self.combo_target_role.setEnabled(True)
            self.combo_count_operator.setEnabled(True)
            self.spin_min_count.setEnabled(True)
            self.combo_judgment.setEnabled(True)
        self._update_size_filter_controls()

    def _update_zone_hint(self, idx: int):
        is_follow = self.chk_follow_label.isChecked()
        anchor_text = f" (🎯 Bám nhãn '{self.combo_anchor_label.currentText().strip()}')" if is_follow else ""

        if not self.grp_zone_rules.isChecked():
            self.lbl_zone_hint.setStyleSheet("background-color: #f0f9ff; border-left: 3px solid #06b6d4; color: #334155; padding: 6px 8px; font-size: 10pt;")
            self.lbl_zone_hint.setText(
                f"👉 <b>✨ Chế Độ Chỉ Highlight{anchor_text}:</b> "
                "Vùng ROI không phán định NG/OK."
            )
            return

        j_res = str(self.combo_judgment.currentData() or 'NG').strip().upper()
        j_hit_txt = "<b>OK</b>, ngược lại ⇒ <b>NG</b>" if j_res == 'OK' else "<b>NG</b>, ngược lại ⇒ <b>OK</b>"

        if idx == 0:  # INSPECTION
            pos_mode = self.combo_position_mode.currentData() or 'CENTER'
            pos_short_desc = {
                'CENTER': "tâm (Center X, Center Y)",
                'EDGE': "bất kỳ cạnh nào",
                'EDGE_LEFT': "cạnh trái (X_MIN)",
                'EDGE_RIGHT': "cạnh phải (X_MAX)",
                'EDGE_TOP': "cạnh trên (Y_MIN)",
                'EDGE_BOTTOM': "cạnh dưới (Y_MAX)",
            }.get(pos_mode, "tâm (Center X, Center Y)")
            self.lbl_zone_hint.setStyleSheet("background-color: #f8fafc; border-left: 3px solid #10b981; color: #334155; padding: 6px 8px; font-size: 10pt;")
            if self.chk_size_filter.isChecked() and (self.chk_size_width.isChecked() or self.chk_size_height.isChecked()):
                sz_conds = []
                if self.chk_size_width.isChecked():
                    sz_conds.append(f"<b>Width {self.combo_width_op.currentData()} {self.spin_width_val.value()}px</b>")
                if self.chk_size_height.isChecked():
                    sz_conds.append(f"<b>Height {self.combo_height_op.currentData()} {self.spin_height_val.value()}px</b>")
                join_txt = " <b>VÀ</b> " if (self.combo_size_logic.currentData() or 'AND') == 'AND' else " <b>HOẶC</b> "
                sz_expr = join_txt.join(sz_conds)
                lbl_txt = self.combo_zone_label.currentText().strip() or "nhãn áp dụng"
                t_role_sz = str(self.combo_target_role.currentData() or 'OK_LABEL').strip().upper()
                role_txt_sz = "Nhãn lỗi (LABEL NG)" if t_role_sz == 'NG_LABEL' else "Nhãn đạt (LABEL OK)"
                if t_role_sz == 'NG_LABEL':
                    empty_rule_txt = f"Không có <b>'{lbl_txt}'</b> trong ROI ⇒ <b>OK</b>"
                elif j_res == 'OK':
                    empty_rule_txt = f"Không có <b>'{lbl_txt}'</b> trong ROI ⇒ <b>NG</b> (thiếu linh kiện)"
                else:
                    empty_rule_txt = f"Không có <b>'{lbl_txt}'</b> trong ROI ⇒ <b>OK</b>"
                self.lbl_zone_hint.setText(
                    f"👉 <b>🟢 Kiểm Tra Kích Thước (Inspection){anchor_text}:</b> "
                    f"[{role_txt_sz}] Với mỗi <b>'{lbl_txt}'</b> có <b>{pos_short_desc}</b> nằm trong ROI: "
                    f"nếu {sz_expr} ⇒ {j_hit_txt}. {empty_rule_txt}. "
                    f"<i>(Nhiều nhãn trong vùng: chỉ cần 1 nhãn NG ⇒ NG; ngoài mọi vùng INSPECTION ⇒ bỏ qua/OK).</i>"
                )
            else:
                self.lbl_zone_hint.setText(
                    f"👉 <b>🟢 Vùng Kiểm Tra (Inspection){anchor_text}:</b> "
                    f"Đối tượng áp dụng khi <b>{pos_short_desc}</b> của khung nhãn nằm trong vùng ROI ⇒ {j_hit_txt}."
                )
        elif idx == 1:  # EXCLUSION
            ex_scope = self.combo_exclusion_scope.currentData() or 'INSIDE'
            if ex_scope == 'OUTSIDE':
                self.lbl_zone_hint.setStyleSheet("background-color: #faf5ff; border-left: 3px solid #a855f7; color: #334155; padding: 6px 8px; font-size: 10pt;")
                self.lbl_zone_hint.setText(
                    f"👉 <b>🟣 Vùng Bỏ Qua Bên Ngoài ROI (Mask Outside){anchor_text}:</b> "
                    "Bất kỳ đối tượng áp dụng nào xuất hiện <b>BÊN NGOÀI</b> vùng ROI sẽ bị bỏ qua; "
                    "các đối tượng <b>BÊN TRONG</b> vùng ROI được giữ lại để bảng Parameters / Task phán định bình thường."
                )
            else:
                self.lbl_zone_hint.setStyleSheet("background-color: #f8fafc; border-left: 3px solid #ef4444; color: #334155; padding: 6px 8px; font-size: 10pt;")
                self.lbl_zone_hint.setText(
                    f"👉 <b>🔴 Vùng Bỏ Qua Bên Trong ROI (Mask Inside){anchor_text}:</b> "
                    "Bất kỳ đối tượng áp dụng nào xuất hiện <b>BÊN TRONG</b> vùng ROI sẽ bị bỏ qua."
                )
        else:  # PRESENCE
            lbl_txt = self.combo_zone_label.currentText().strip() or "nhãn áp dụng"
            t_role = self.combo_target_role.currentData() or 'OK_LABEL'
            c_op = self.combo_count_operator.currentData() or '<'
            t_cnt = self.spin_min_count.value()
            role_label = "Nhãn lỗi (NG)" if t_role == 'NG_LABEL' else "Nhãn đạt (OK)"
            op_text_map = {
                '!=': f"khác <b>{t_cnt}</b> (!= {t_cnt})",
                '==': f"bằng <b>{t_cnt}</b> (== {t_cnt})",
                '>':  f"lớn hơn <b>{t_cnt}</b> (> {t_cnt})",
                '<':  f"bé hơn <b>{t_cnt}</b> (< {t_cnt})",
                '>=': f"lớn hơn hoặc bằng <b>{t_cnt}</b> (>= {t_cnt})",
                '<=': f"bé hơn hoặc bằng <b>{t_cnt}</b> (<= {t_cnt})",
            }
            op_desc = op_text_map.get(c_op, f"{c_op} {t_cnt}")
            self.lbl_zone_hint.setStyleSheet("background-color: #f8fafc; border-left: 3px solid #3b82f6; color: #334155; padding: 6px 8px; font-size: 10pt;")
            self.lbl_zone_hint.setText(
                f"👉 <b>🔵 Vùng Đếm & Hiện Diện (Presence){anchor_text}:</b> "
                f"[{role_label}] Nếu số lượng <b>'{lbl_txt}'</b> trong vùng ROI {op_desc} ⇒ {j_hit_txt}."
            )

    def _on_zone_type_changed(self, idx: int):
        self._apply_zone_type_control_states(idx)
        self._update_zone_hint(idx)

        if not self._updating_form:
            self._on_zone_field_changed()

    def _on_zone_field_changed(self):
        if self._updating_form:
            return
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if 0 <= idx < len(zones):
            z = zones[idx]
            z['name'] = self.txt_zone_name.text().strip() or f"Vùng {idx+1}"
            z['rule_enabled'] = self.grp_zone_rules.isChecked()

            type_idx = self.combo_zone_type.currentIndex()
            if type_idx == 1:
                z['zone_type'] = 'EXCLUSION'
            elif type_idx == 2:
                z['zone_type'] = 'PRESENCE'
            else:
                z['zone_type'] = 'INSPECTION'

            lbl_txt = self.combo_zone_label.currentText().strip()
            if lbl_txt.startswith("ALL"):
                z['target_label'] = 'ALL'
            else:
                z['target_label'] = lbl_txt

            z['position_mode'] = self.combo_position_mode.currentData() or 'CENTER'
            z['size_filter_enabled'] = self.chk_size_filter.isChecked()
            z['width_enabled'] = self.chk_size_width.isChecked()
            z['width_op'] = str(self.combo_width_op.currentData() or '>').strip()
            z['width_val'] = int(self.spin_width_val.value())
            z['height_enabled'] = self.chk_size_height.isChecked()
            z['height_op'] = str(self.combo_height_op.currentData() or '>').strip()
            z['height_val'] = int(self.spin_height_val.value())
            z['size_logic'] = str(self.combo_size_logic.currentData() or 'AND').strip().upper()
            z['exclusion_scope'] = self.combo_exclusion_scope.currentData() or 'INSIDE'
            z['target_role'] = self.combo_target_role.currentData() or 'OK_LABEL'
            z['count_operator'] = self.combo_count_operator.currentData() or '<'
            cnt_val = self.spin_min_count.value()
            z['min_count'] = cnt_val
            z['target_count'] = cnt_val
            z['condition_true_result'] = str(self.combo_judgment.currentData() or 'NG').strip().upper()

            z['follow_label_enabled'] = self.chk_follow_label.isChecked()
            z['anchor_label'] = self.combo_anchor_label.currentText().strip()
            z['follow_mode'] = self.combo_follow_mode.currentData() or 'CENTER'
            z['offset_dx'] = round(float(self.spin_offset_dx.value()), 4)
            z['offset_dy'] = round(float(self.spin_offset_dy.value()), 4)

            self._update_follow_offset_controls()
            self._update_zone_hint(type_idx)
            self.canvas.update()
            self._refresh_zones_table()

    def _on_canvas_zone_selected(self, index: int):
        self._refresh_zones_table()
        self._update_zone_detail_fields(index)

    def _on_canvas_zones_changed(self):
        self._refresh_zones_table()
        if 0 <= self.canvas.selected_idx < len(self.canvas.get_zones()):
            z = self.canvas.get_zones()[self.canvas.selected_idx]
            rect = z['rect']
            if z.get('follow_label_enabled') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                self._updating_form = True
                self.spin_offset_dx.setValue(float(z.get('offset_dx', 0.0) or 0.0))
                self.spin_offset_dy.setValue(float(z.get('offset_dy', 0.0) or 0.0))
                self._updating_form = False
                self._update_follow_offset_controls()
            follow_mode_str = str(z.get('follow_mode') or 'CENTER').upper()
            if z.get('follow_label_enabled'):
                off_str = f" (Offset ΔX={float(z.get('offset_dx', 0.0)):+.3f}, ΔY={float(z.get('offset_dy', 0.0)):+.3f})" if follow_mode_str == 'OFFSET' else ""
                follow_info = f" | 🎯 Bám nhãn: '{z.get('anchor_label')}'{off_str}"
            else:
                follow_info = " | 📌 Tọa độ cố định"
            self.lbl_canvas_status.setText(
                f"🎯 Đang chọn: {z['name']} "
                f"| Tọa độ: X1={rect[0]:.3f}, Y1={rect[1]:.3f}, X2={rect[2]:.3f}, Y2={rect[3]:.3f} "
                f"(Kích thước: {((rect[2]-rect[0])*100):.1f}% x {((rect[3]-rect[1])*100):.1f}%){follow_info}"
            )

    def _on_table_zone_selection_changed(self):
        selected_rows = self.table_zones.selectionModel().selectedRows()
        if selected_rows:
            row = selected_rows[0].row()
            self.canvas.select_zone(row)

    def _on_load_sample_image(self):
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Chọn Ảnh Mẫu Phôi Sản Phẩm", "",
            "Hình Ảnh (*.png *.jpg *.jpeg *.bmp);;Tất Cả (*.*)"
        )
        if file_path:
            loaded = self.canvas.load_image_from_path(file_path)
            if not loaded:
                QtWidgets.QMessageBox.warning(self, "Lỗi", "Không thể đọc tệp ảnh đã chọn.")

    def _on_delete_selected_zone(self):
        self.canvas.delete_selected_zone()

    def _on_clear_all_zones(self):
        if QtWidgets.QMessageBox.question(
            self, "Xác Nhận", "Bạn có chắc chắn muốn xóa tất cả các vùng ROI hiện tại?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
        ) == QtWidgets.QMessageBox.Yes:
            self.canvas.clear_all_zones()

    # ----------------------- LƯU CẤU HÌNH VÀ ĐỒNG BỘ -----------------------
    def _on_save_config(self):
        task_name = self.txt_task_name.text().strip()
        if not task_name:
            QtWidgets.QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập Tên Task!")
            self.txt_task_name.setFocus()
            return

        zones = self.canvas.get_zones()
        if not zones:
            QtWidgets.QMessageBox.warning(self, "Chưa có vùng ROI", "Vui lòng vẽ ít nhất một vùng ROI kiểm tra trên khung nhìn!")
            return

        apply_shots_val = ''
        if hasattr(self, 'shot_scope_widget'):
            ok_scope, apply_shots_val = self.shot_scope_widget.validate_and_get_apply_shots(parent=self)
            if not ok_scope:
                return

        # Prepare Task Data (Đơn Model Scope / hoặc Phạm Vi Shot chỉ định)
        task_data = {
            'id': self.task_data.get('id'),
            'camera_id': self.camera_id,
            'model_id': self.model_id,
            'task_name': task_name,
            'task_type': 'ROI_ZONE_INSPECTION',
            'logic_mode': 'ALL_PASS',
            'action_on_fail': self.combo_action_fail.currentText(),
            'enabled': self.chk_task_enabled.isChecked(),
            'assign_register': self.txt_plc_register.text().strip(),
            'value_state': self.spin_plc_state.value(),
            'value_bit_on': self.spin_plc_ok.value(),
            'value_ok': self.spin_plc_ok.value(),
            'value_bit_off': self.spin_plc_ng.value(),
            'value_ng': self.spin_plc_ng.value(),
            'apply_shots': apply_shots_val,
        }

        rule_data = {
            'zones': zones,
            'default_target': '',
            'action_mode': 'DEFECT_FILTER',
            'description': self.txt_description.text().strip()
        }

        saved_id = save_roi_task_and_rule(self.cursor, self.connection, task_data, rule_data)
        if not saved_id:
            QtWidgets.QMessageBox.critical(self, "Lỗi Database", "Không thể lưu cấu hình Task ROI vào cơ sở dữ liệu!")
            return

        task_data['id'] = saved_id

        # Đồng bộ trực tiếp vào bộ nhớ RAM Process_Model.dict_active_tasks CHO RIÊNG TAB MODEL NÀY
        try:
            from module_3.handle_option_models import Process_Model
            cam_str = str(self.camera_id).lower().replace("camera-", "").replace("built-in-", "").strip()
            mod_str = str(self.model_id).lower().replace("model-", "").replace("model", "").strip()

            if hasattr(Process_Model, 'dict_active_tasks') and isinstance(Process_Model.dict_active_tasks, dict):
                # Khóa Model dạng ('camera-X', 'model-Y')
                for km, tlist in Process_Model.dict_active_tasks.items():
                    if isinstance(km, (tuple, list)) and len(km) >= 2:
                        c_k = str(km[0]).lower().replace("camera-", "").replace("built-in-", "").strip()
                        m_k = str(km[1]).lower().replace("model-", "").replace("model", "").strip()
                        if c_k == cam_str and m_k == mod_str and isinstance(tlist, list):
                            found = False
                            for mem_task in tlist:
                                if mem_task.get('id') == saved_id:
                                    mem_task.update(task_data)
                                    mem_task['roi_rule'] = rule_data
                                    found = True
                                    break
                            if not found:
                                new_t = dict(task_data)
                                new_t['id'] = saved_id
                                new_t['roi_rule'] = rule_data
                                tlist.append(new_t)
        except Exception as e:
            _log.warning("Lỗi đồng bộ bộ nhớ RAM Process_Model cho Task ROI: %s", e)

        QtWidgets.QMessageBox.information(
            self, "Thành Công",
            f"Đã lưu thành công Task ROI '{task_name}' (ID: {saved_id}) cho Model {self.model_id}!\nCấu hình gồm {len(zones)} vùng đã được kích hoạt tức thì."
        )
        self.accept()

