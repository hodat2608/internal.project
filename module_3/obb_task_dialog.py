# -*- coding: utf-8 -*-
"""
Module: obb_task_dialog.py
Mục đích: Cửa sổ giao diện All-in-One cho Card 4 — OBB Inspector Studio (OBB_INSPECTION).
Độc lập hoàn toàn với các dialog Bounding Box cũ.
Tích hợp đầy đủ trong 1 cửa sổ duy nhất:
  - Bên trái: Interactive OBB Canvas (tải ảnh mẫu, tự detect thử OBB trực tiếp, vẽ/kéo/co giãn vùng ROI OBB, chấm tâm & góc mẫu).
  - Bên phải: 4 Tab chuyên biệt:
      1. 🧭 Kiểm Tra Góc Nghiêng (Angle Min / Max, -90°..+90° hoặc 0°..180°)
      2. 📐 Quan Hệ & Toán Tử OBB (ANGLE_DIFF tuần hoàn mod 180°, OBB_WIDTH/HEIGHT/AREA, DIST)
      3. 🖼️ Vùng ROI OBB (4 đỉnh đa giác + ROI tự xoay theo góc nhãn Anchor)
      4. 🔌 Thanh Ghi PLC & Phán Định
"""

import math
import uuid
from typing import Optional, List, Dict, Any

import cv2
import numpy as np
from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QPen, QBrush, QColor, QFont, QImage, QPixmap

from app_logger.app_logger import get_logger
from module_3.obb_task_db import save_obb_task_and_rule, default_obb_rule_data
from module_3.obb_task_engine import normalize_obb_angle_deg

_log = get_logger('module_3.obb_task_dialog')


class ObbZoneCanvasWidget(QtWidgets.QWidget):
    """Canvas trực quan hỗ trợ vẽ/chỉnh sửa vùng ROI OBB, chấm tâm mẫu Anchor và hiển thị preview OBB detect."""
    zoneSelected = QtCore.pyqtSignal(int)
    zonesChanged = QtCore.pyqtSignal()
    anchorRefPicked = QtCore.pyqtSignal(float, float)

    HANDLE_SIZE = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 420)
        self.setMouseTracking(True)
        self.pixmap: Optional[QPixmap] = None
        self.zones: List[Dict[str, Any]] = []
        self.selected_idx: int = -1
        self.preview_obbs: List[Dict[str, Any]] = []  # Kết quả detect thử OBB trên ảnh mẫu

        self._mode = 'IDLE'  # IDLE, DRAWING, MOVING, RESIZING, DRAGGING_ANCHOR
        self._pick_anchor_mode = False
        self._active_handle = None
        self._drag_start = QPointF()
        self._orig_rect = [0.1, 0.1, 0.5, 0.5]
        self._draw_start_norm = QPointF()

    def load_image_from_path(self, path: str) -> bool:
        pix = QPixmap(path)
        if pix.isNull():
            return False
        self.pixmap = pix
        self.preview_obbs = []
        self.update()
        return True

    def set_preview_obbs(self, obbs: List[Dict[str, Any]]):
        self.preview_obbs = list(obbs or [])
        self.update()

    def set_pick_anchor_mode(self, enabled: bool):
        self._pick_anchor_mode = bool(enabled)
        self.setCursor(Qt.CrossCursor if self._pick_anchor_mode else Qt.ArrowCursor)
        self.update()

    def set_zones(self, zones: List[Dict[str, Any]]):
        self.zones = []
        for idx, z in enumerate(zones or []):
            z_copy = dict(z)
            if 'id' not in z_copy:
                z_copy['id'] = uuid.uuid4().hex[:6]
            if 'name' not in z_copy:
                z_copy['name'] = f"OBB ROI {idx + 1}"
            rect = z_copy.get('rect', [0.1, 0.1, 0.5, 0.5])
            if not isinstance(rect, (list, tuple)) or len(rect) != 4:
                rect = [0.1, 0.1, 0.5, 0.5]
            z_copy['rect'] = [float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])]
            z_copy.setdefault('rule_enabled', True)
            z_copy.setdefault('zone_type', 'INSPECTION')
            z_copy.setdefault('exclusion_scope', 'INSIDE')
            z_copy.setdefault('target_label', 'ALL')
            z_copy.setdefault('position_mode', 'POLYGON_ANY')
            z_copy.setdefault('target_role', 'OK_LABEL')
            z_copy.setdefault('count_operator', '<')
            z_copy.setdefault('target_count', 1)
            z_copy.setdefault('follow_label_enabled', False)
            z_copy.setdefault('anchor_label', '')
            z_copy.setdefault('follow_mode', 'OFFSET')
            z_copy.setdefault('follow_rotation', True)
            z_copy.setdefault('offset_dx', 0.0)
            z_copy.setdefault('offset_dy', 0.0)
            z_copy.setdefault('anchor_ref_angle', 0.0)
            self.zones.append(z_copy)

        self.selected_idx = 0 if self.zones else -1
        self.update()
        self.zoneSelected.emit(self.selected_idx)
        self.zonesChanged.emit()

    def get_zones(self) -> List[Dict[str, Any]]:
        return self.zones

    def add_new_zone(self, zone_type: str = 'INSPECTION', default_anchor: str = ''):
        idx = len(self.zones) + 1
        off = ((idx - 1) % 5) * 0.04
        x1 = min(0.55, 0.15 + off)
        y1 = min(0.55, 0.15 + off)
        new_z = {
            'id': uuid.uuid4().hex[:6],
            'name': f"OBB ROI {idx}",
            'rule_enabled': True,
            'zone_type': zone_type,
            'exclusion_scope': 'INSIDE',
            'target_label': 'ALL',
            'position_mode': 'POLYGON_ANY',
            'target_role': 'OK_LABEL',
            'count_operator': '<',
            'target_count': 1,
            'rect': [round(x1, 4), round(y1, 4), round(min(0.95, x1 + 0.3), 4), round(min(0.95, y1 + 0.3), 4)],
            'follow_label_enabled': False,
            'anchor_label': default_anchor,
            'follow_mode': 'OFFSET',
            'follow_rotation': True,
            'offset_dx': 0.0,
            'offset_dy': 0.0,
            'anchor_ref_pos': [round(x1 + 0.15, 4), round(y1 + 0.15, 4)],
            'anchor_ref_angle': 0.0,
        }
        self.zones.append(new_z)
        self.selected_idx = len(self.zones) - 1
        self.update()
        self.zoneSelected.emit(self.selected_idx)
        self.zonesChanged.emit()

    def delete_selected_zone(self):
        if 0 <= self.selected_idx < len(self.zones):
            self.zones.pop(self.selected_idx)
            self.selected_idx = min(self.selected_idx, len(self.zones) - 1)
            self.update()
            self.zoneSelected.emit(self.selected_idx)
            self.zonesChanged.emit()

    def select_zone(self, idx: int):
        if -1 <= idx < len(self.zones) and idx != self.selected_idx:
            self.selected_idx = idx
            self.update()
            self.zoneSelected.emit(self.selected_idx)

    def _get_image_rect(self) -> QRectF:
        w, h = self.width(), self.height()
        if self.pixmap is None or self.pixmap.isNull():
            margin = 16
            return QRectF(margin, margin, max(10, w - 2 * margin), max(10, h - 2 * margin))
        pw, ph = self.pixmap.width(), self.pixmap.height()
        scale = min(w / max(1, pw), h / max(1, ph))
        dw, dh = pw * scale, ph * scale
        return QRectF((w - dw) / 2.0, (h - dh) / 2.0, dw, dh)

    def _norm_to_widget(self, nx: float, ny: float) -> QPointF:
        ir = self._get_image_rect()
        return QPointF(ir.left() + nx * ir.width(), ir.top() + ny * ir.height())

    def _widget_to_norm(self, pt: QPointF) -> QPointF:
        ir = self._get_image_rect()
        nx = (pt.x() - ir.left()) / max(1.0, ir.width())
        ny = (pt.y() - ir.top()) / max(1.0, ir.height())
        return QPointF(max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))

    def _get_zone_anchor_ref(self, z: Dict[str, Any]):
        pos = z.get('anchor_ref_pos')
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            return float(pos[0]), float(pos[1])
        rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
        cx = (rect[0] + rect[2]) / 2.0
        cy = (rect[1] + rect[3]) / 2.0
        return (
            max(0.0, min(1.0, cx - float(z.get('offset_dx', 0.0) or 0.0))),
            max(0.0, min(1.0, cy - float(z.get('offset_dy', 0.0) or 0.0))),
        )

    def _sync_zone_offset_from_rect(self, z: Dict[str, Any]):
        if not z.get('follow_label_enabled'):
            return
        if str(z.get('follow_mode') or '').upper() != 'OFFSET':
            return
        ax, ay = self._get_zone_anchor_ref(z)
        rect = z['rect']
        cx = (rect[0] + rect[2]) / 2.0
        cy = (rect[1] + rect[3]) / 2.0
        z['offset_dx'] = round(cx - ax, 4)
        z['offset_dy'] = round(cy - ay, 4)

    def _get_handles(self, rect_norm: List[float]) -> Dict[str, QPointF]:
        p1 = self._norm_to_widget(rect_norm[0], rect_norm[1])
        p2 = self._norm_to_widget(rect_norm[2], rect_norm[3])
        mx = (p1.x() + p2.x()) / 2.0
        my = (p1.y() + p2.y()) / 2.0
        return {
            'tl': p1, 'tr': QPointF(p2.x(), p1.y()),
            'bl': QPointF(p1.x(), p2.y()), 'br': p2,
            't': QPointF(mx, p1.y()), 'b': QPointF(mx, p2.y()),
            'l': QPointF(p1.x(), my), 'r': QPointF(p2.x(), my),
        }

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0f172a"))

        ir = self._get_image_rect()
        if self.pixmap is not None and not self.pixmap.isNull():
            painter.drawPixmap(ir.toRect(), self.pixmap)
        else:
            painter.fillRect(ir, QColor("#1e293b"))
            painter.setPen(QPen(QColor("#334155"), 1, Qt.DashLine))
            painter.drawRect(ir)
            painter.setPen(QColor("#94a3b8"))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(
                ir, Qt.AlignCenter,
                "📷 Nhấn '📂 Tải Ảnh Mẫu' để nạp ảnh kiểm tra OBB\n"
                "hoặc kéo chuột trực tiếp tại đây để vẽ vùng ROI OBB."
            )

        # Vẽ kết quả preview OBB (nếu người dùng đã bấm Tự Detect thử)
        if self.preview_obbs and self.pixmap and not self.pixmap.isNull():
            pw, ph = max(1, self.pixmap.width()), max(1, self.pixmap.height())
            for obb in self.preview_obbs:
                pts = obb.get('obb_pts') or []
                if len(pts) == 4:
                    qpts = [self._norm_to_widget(p[0] / pw, p[1] / ph) for p in pts]
                    painter.setPen(QPen(QColor("#22d3ee"), 2))
                    for i in range(4):
                        painter.drawLine(qpts[i], qpts[(i + 1) % 4])
                    cx_w = self._norm_to_widget(obb['cx'] / pw, obb['cy'] / ph)
                    painter.setBrush(QBrush(QColor("#22d3ee")))
                    painter.drawEllipse(cx_w, 4, 4)
                    painter.setPen(QColor("#ecfeff"))
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    painter.drawText(
                        int(cx_w.x()) + 6, int(cx_w.y()) - 4,
                        f"{obb['label']} ({obb['angle_deg']:+.1f}°)"
                    )

        # Vẽ các vùng ROI OBB
        for idx, z in enumerate(self.zones):
            r = z['rect']
            p1 = self._norm_to_widget(min(r[0], r[2]), min(r[1], r[3]))
            p2 = self._norm_to_widget(max(r[0], r[2]), max(r[1], r[3]))
            qrect = QRectF(p1, p2)

            rule_en = bool(z.get('rule_enabled', True))
            zt = str(z.get('zone_type') or 'INSPECTION').upper()
            if not rule_en:
                base_c = QColor("#06b6d4")
            elif zt == 'EXCLUSION':
                base_c = QColor("#a855f7") if str(z.get('exclusion_scope') or 'INSIDE').upper() == 'OUTSIDE' else QColor("#ef4444")
            elif zt == 'PRESENCE':
                base_c = QColor("#3b82f6")
            else:
                base_c = QColor("#10b981")

            fill_c = QColor(base_c)
            fill_c.setAlpha(55 if idx == self.selected_idx else 30)
            pen_style = Qt.DashLine if (not rule_en or zt == 'EXCLUSION') else Qt.SolidLine
            painter.setPen(QPen(base_c, 3 if idx == self.selected_idx else 2, pen_style))
            painter.setBrush(QBrush(fill_c))
            painter.drawRect(qrect)

            # Label tag
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.setPen(QColor("#ffffff"))
            tag = z.get('name', f'ROI {idx + 1}')
            if z.get('follow_label_enabled'):
                rot_tag = " 🔄" if z.get('follow_rotation') else ""
                tag += f" [🎯 {z.get('anchor_label', '')}{rot_tag}]"
            painter.drawText(int(qrect.left()) + 5, int(qrect.top()) + 16, tag)

            if idx == self.selected_idx:
                # 8 resize handles
                painter.setBrush(QBrush(QColor("#ffffff")))
                painter.setPen(QPen(base_c, 2))
                hs = self.HANDLE_SIZE
                for hp in self._get_handles(r).values():
                    painter.drawRect(QRectF(hp.x() - hs / 2, hp.y() - hs / 2, hs, hs))

                # Anchor reference point + yellow dashed offset vector
                if z.get('follow_label_enabled') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                    ax, ay = self._get_zone_anchor_ref(z)
                    ap = self._norm_to_widget(ax, ay)
                    cp = qrect.center()
                    painter.setPen(QPen(QColor("#facc15"), 2, Qt.DashLine))
                    painter.drawLine(ap, cp)
                    painter.setBrush(QBrush(QColor("#facc15")))
                    painter.setPen(QPen(QColor("#be123c"), 2))
                    painter.drawEllipse(ap, 6, 6)
                    painter.setPen(QColor("#fef08a"))
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    painter.drawText(int(ap.x()) + 8, int(ap.y()) - 6, f"🎯 Tâm mẫu ({float(z.get('anchor_ref_angle', 0.0)):+.1f}°)")

        if self._pick_anchor_mode:
            painter.fillRect(QRectF(ir.left(), ir.top(), ir.width(), 28), QColor(245, 158, 11, 220))
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(ir.left(), ir.top(), ir.width(), 28),
                Qt.AlignCenter,
                "📍 CLICK VÀO TÂM NHÃN ĐỊNH VỊ MẪU TRÊN ẢNH ĐỂ LƯU KHOẢNG CÁCH OFFSET (ΔX, ΔY)"
            )

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pt = QPointF(event.pos())
        norm = self._widget_to_norm(pt)

        # Chế độ chấm tâm Anchor mẫu
        if self._pick_anchor_mode and 0 <= self.selected_idx < len(self.zones):
            z = self.zones[self.selected_idx]
            z['anchor_ref_pos'] = [round(norm.x(), 4), round(norm.y(), 4)]
            self._sync_zone_offset_from_rect(z)
            self._pick_anchor_mode = False
            self.setCursor(Qt.ArrowCursor)
            self.anchorRefPicked.emit(float(z.get('offset_dx', 0.0)), float(z.get('offset_dy', 0.0)))
            self.zonesChanged.emit()
            self.update()
            return

        # Kiểm tra kéo điểm tâm mẫu Anchor của vùng đang chọn
        if 0 <= self.selected_idx < len(self.zones):
            z = self.zones[self.selected_idx]
            if z.get('follow_label_enabled') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                ax, ay = self._get_zone_anchor_ref(z)
                ap = self._norm_to_widget(ax, ay)
                if math.hypot(pt.x() - ap.x(), pt.y() - ap.y()) <= 12:
                    self._mode = 'DRAGGING_ANCHOR'
                    return

            # Kiểm tra 8 resize handles
            for hname, hp in self._get_handles(z['rect']).items():
                if abs(pt.x() - hp.x()) <= self.HANDLE_SIZE and abs(pt.y() - hp.y()) <= self.HANDLE_SIZE:
                    self._mode = 'RESIZING'
                    self._active_handle = hname
                    self._drag_start = norm
                    self._orig_rect = list(z['rect'])
                    return

        # Chọn hoặc di chuyển vùng hiện có
        for idx in range(len(self.zones) - 1, -1, -1):
            r = self.zones[idx]['rect']
            if min(r[0], r[2]) <= norm.x() <= max(r[0], r[2]) and min(r[1], r[3]) <= norm.y() <= max(r[1], r[3]):
                self.selected_idx = idx
                self._mode = 'MOVING'
                self._drag_start = norm
                self._orig_rect = list(r)
                self.zoneSelected.emit(idx)
                self.update()
                return

        # Vẽ vùng mới
        self._mode = 'DRAWING'
        self._draw_start_norm = norm
        new_z = {
            'id': uuid.uuid4().hex[:6],
            'name': f"OBB ROI {len(self.zones) + 1}",
            'rule_enabled': True,
            'zone_type': 'INSPECTION',
            'exclusion_scope': 'INSIDE',
            'target_label': 'ALL',
            'position_mode': 'POLYGON_ANY',
            'target_role': 'OK_LABEL',
            'count_operator': '<',
            'target_count': 1,
            'rect': [round(norm.x(), 4), round(norm.y(), 4), round(norm.x(), 4), round(norm.y(), 4)],
            'follow_label_enabled': False,
            'anchor_label': '',
            'follow_mode': 'OFFSET',
            'follow_rotation': True,
            'offset_dx': 0.0,
            'offset_dy': 0.0,
            'anchor_ref_pos': [round(norm.x(), 4), round(norm.y(), 4)],
            'anchor_ref_angle': 0.0,
        }
        self.zones.append(new_z)
        self.selected_idx = len(self.zones) - 1
        self.zoneSelected.emit(self.selected_idx)
        self.update()

    def mouseMoveEvent(self, event):
        if self._mode == 'IDLE' or not (0 <= self.selected_idx < len(self.zones)):
            return
        norm = self._widget_to_norm(QPointF(event.pos()))
        z = self.zones[self.selected_idx]

        if self._mode == 'DRAGGING_ANCHOR':
            z['anchor_ref_pos'] = [round(norm.x(), 4), round(norm.y(), 4)]
            self._sync_zone_offset_from_rect(z)
            self.zonesChanged.emit()
            self.update()
            return

        if self._mode == 'DRAWING':
            z['rect'] = [
                round(min(self._draw_start_norm.x(), norm.x()), 4),
                round(min(self._draw_start_norm.y(), norm.y()), 4),
                round(max(self._draw_start_norm.x(), norm.x()), 4),
                round(max(self._draw_start_norm.y(), norm.y()), 4),
            ]
            self.update()
        elif self._mode == 'MOVING':
            dx = norm.x() - self._drag_start.x()
            dy = norm.y() - self._drag_start.y()
            x1, y1, x2, y2 = self._orig_rect
            w_r, h_r = x2 - x1, y2 - y1
            nx1 = max(0.0, min(1.0 - w_r, x1 + dx))
            ny1 = max(0.0, min(1.0 - h_r, y1 + dy))
            z['rect'] = [round(nx1, 4), round(ny1, 4), round(nx1 + w_r, 4), round(ny1 + h_r, 4)]
            self._sync_zone_offset_from_rect(z)
            self.update()
        elif self._mode == 'RESIZING':
            x1, y1, x2, y2 = list(self._orig_rect)
            h = self._active_handle or ''
            if 'l' in h:
                x1 = min(x2 - 0.02, norm.x())
            if 'r' in h:
                x2 = max(x1 + 0.02, norm.x())
            if 't' in h:
                y1 = min(y2 - 0.02, norm.y())
            if 'b' in h:
                y2 = max(y1 + 0.02, norm.y())
            z['rect'] = [round(max(0.0, x1), 4), round(max(0.0, y1), 4), round(min(1.0, x2), 4), round(min(1.0, y2), 4)]
            self._sync_zone_offset_from_rect(z)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._mode == 'DRAWING' and 0 <= self.selected_idx < len(self.zones):
            r = self.zones[self.selected_idx]['rect']
            if abs(r[2] - r[0]) < 0.015 or abs(r[3] - r[1]) < 0.015:
                self.zones.pop(self.selected_idx)
                self.selected_idx = len(self.zones) - 1
                self.zoneSelected.emit(self.selected_idx)
        if self._mode != 'IDLE':
            self._mode = 'IDLE'
            self._active_handle = None
            self.zonesChanged.emit()
            self.update()


class _AutoFitTabBar(QtWidgets.QTabBar):
    """QTabBar tự tính chính xác độ rộng theo nội dung chữ (kể cả emoji & font đậm), không bị khuyết chữ."""

    def tabSizeHint(self, index: int) -> QtCore.QSize:
        base = super().tabSizeHint(index)
        txt = self.tabText(index)
        f = QFont(self.font())
        f.setWeight(QFont.DemiBold)
        fm = QtGui.QFontMetrics(f)
        w = fm.horizontalAdvance(txt) + 40
        h = max(base.height(), fm.height() + 18)
        return QtCore.QSize(max(base.width(), w), h)


class ObbTaskEditorDialog(QtWidgets.QDialog):
    """Cửa sổ All-in-One cho Card 4 — OBB Inspector Studio (OBB_INSPECTION)."""

    def __init__(
        self,
        camera_id: int,
        model_id: int,
        task_data: Optional[Dict[str, Any]] = None,
        rule_data: Optional[Dict[str, Any]] = None,
        available_labels: Optional[List[str]] = None,
        cursor=None,
        connection=None,
        parent=None,
    ):
        super().__init__(parent)
        self.camera_id = camera_id
        self.model_id = model_id
        self.task_data = dict(task_data or {})
        self.rule_data = default_obb_rule_data()
        if isinstance(rule_data, dict):
            self.rule_data.update(rule_data)
        self.available_labels = list(available_labels or [])
        self.cursor = cursor
        self.connection = connection
        self._updating_roi_form = False

        self.angle_rules: List[Dict[str, Any]] = list(self.rule_data.get('angle_rules') or [])
        self.relation_rules: List[Dict[str, Any]] = list(self.rule_data.get('relation_rules') or [])

        self.setWindowTitle(f"🧭 OBB Inspector Studio — Camera {self.camera_id} | Model {self.model_id}")
        self.setFont(QFont("Segoe UI", 10))
        self.resize(1500, 900)
        self.setMinimumSize(1180, 700)
        self._init_ui()
        self._load_data()

    def _init_ui(self):
        self.setStyleSheet("""
            QDialog { background-color: #f8fafc; font-family: 'Segoe UI'; font-size: 10pt; }
            QGroupBox {
                font-weight: 700; color: #0f172a; background-color: #ffffff;
                border: 1px solid #cbd5e1; border-radius: 8px; margin-top: 10px; padding: 12px 10px 10px 10px;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }
            QTabWidget::pane { border: 1px solid #cbd5e1; background: #ffffff; border-radius: 6px; }
            QTabBar::tab {
                background: #e2e8f0; color: #334155; padding: 8px 14px; font-weight: 600;
                border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 3px;
            }
            QTabBar::tab:selected { background: #0f766e; color: #ffffff; }
            QTableWidget {
                background: #ffffff; alternate-background-color: #f8fafc;
                border: 1px solid #cbd5e1; border-radius: 6px; gridline-color: #e2e8f0;
            }
            QHeaderView::section {
                background: #f1f5f9; color: #334155; font-weight: 700; padding: 5px;
                border: none; border-bottom: 1px solid #cbd5e1; border-right: 1px solid #cbd5e1;
            }
        """)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header Bar: Task Name + Enable + Angle Display Mode
        top_bar = QtWidgets.QFrame()
        top_bar.setStyleSheet("background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px;")
        top_lay = QtWidgets.QHBoxLayout(top_bar)
        top_lay.setSpacing(12)

        top_lay.addWidget(QtWidgets.QLabel("<b>Tên Task OBB:</b>"))
        self.txt_task_name = QtWidgets.QLineEdit()
        self.txt_task_name.setMinimumWidth(240)
        top_lay.addWidget(self.txt_task_name)

        self.chk_enabled = QtWidgets.QCheckBox("Kích hoạt [✓]")
        self.chk_enabled.setChecked(True)
        self.chk_enabled.setStyleSheet("font-weight: 600; color: #15803d;")
        top_lay.addWidget(self.chk_enabled)

        top_lay.addWidget(QtWidgets.QLabel("<b>Dải Góc Chuẩn:</b>"))
        self.combo_angle_display = QtWidgets.QComboBox()
        self.combo_angle_display.addItem("-90° .. +90° (0° = Nằm ngang — Mặc định)", "SIGNED_90")
        self.combo_angle_display.addItem("0° .. 180° (Chiều kim đồng hồ)", "RANGE_180")
        top_lay.addWidget(self.combo_angle_display)
        top_lay.addStretch()
        root.addWidget(top_bar)

        # Body Split: Left Canvas + Right 4 Tabs
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)

        # --- LEFT: INTERACTIVE OBB CANVAS ---
        left_box = QtWidgets.QGroupBox("🖼️ Khung Nhìn Ảnh Mẫu & Preview OBB / Vùng ROI")
        left_lay = QtWidgets.QVBoxLayout(left_box)
        left_lay.setSpacing(8)

        tb = QtWidgets.QHBoxLayout()
        self.btn_load_img = QtWidgets.QPushButton("📂 Tải Ảnh Mẫu")
        self.btn_load_img.clicked.connect(self._on_load_sample_image)
        tb.addWidget(self.btn_load_img)

        self.btn_preview_obb = QtWidgets.QPushButton("🤖 Detect Thử OBB")
        self.btn_preview_obb.setStyleSheet("background:#e0f2fe; color:#0369a1; border:1px solid #7dd3fc; border-radius:4px; padding:5px 10px; font-weight:600;")
        self.btn_preview_obb.clicked.connect(self._on_preview_detect_obb)
        tb.addWidget(self.btn_preview_obb)

        self.btn_add_roi = QtWidgets.QPushButton("➕ Thêm Vùng ROI")
        self.btn_add_roi.setStyleSheet("background:#ecfdf5; color:#047857; border:1px solid #6ee7b7; border-radius:4px; padding:5px 10px; font-weight:600;")
        self.btn_add_roi.clicked.connect(lambda: self.canvas.add_new_zone('INSPECTION', self.available_labels[0] if self.available_labels else ''))
        tb.addWidget(self.btn_add_roi)

        self.btn_del_roi = QtWidgets.QPushButton("🗑️ Xóa Vùng")
        self.btn_del_roi.setStyleSheet("background:#fee2e2; color:#b91c1c; border:1px solid #fca5a5; border-radius:4px; padding:5px 10px; font-weight:600;")
        tb.addWidget(self.btn_del_roi)
        tb.addStretch()
        left_lay.addLayout(tb)

        self.canvas = ObbZoneCanvasWidget(self)
        self.btn_del_roi.clicked.connect(self.canvas.delete_selected_zone)
        self.canvas.zoneSelected.connect(self._on_roi_selected)
        self.canvas.zonesChanged.connect(self._on_roi_zones_changed)
        self.canvas.anchorRefPicked.connect(self._on_anchor_ref_picked)
        left_lay.addWidget(self.canvas, 1)

        self.lbl_canvas_info = QtWidgets.QLabel("💡 Mẹo: Tải ảnh mẫu rồi bấm '🤖 Detect Thử OBB' để xem góc nghiêng thực tế của từng đối tượng trước khi đặt ngưỡng.")
        self.lbl_canvas_info.setStyleSheet("color: #475569; font-size: 9.5pt;")
        self.lbl_canvas_info.setWordWrap(True)
        left_lay.addWidget(self.lbl_canvas_info)
        body.addWidget(left_box, 5)

        # --- RIGHT: 4-TAB OBB STUDIO ---
        self.tabs = QtWidgets.QTabWidget()
        tab_bar = _AutoFitTabBar(self.tabs)
        tab_bar.setExpanding(False)
        tab_bar.setElideMode(Qt.ElideNone)
        tab_bar.setUsesScrollButtons(True)
        self.tabs.setTabBar(tab_bar)
        self.tabs.addTab(self._build_tab_angles(), "🧭 1. Kiểm Tra Góc")
        self.tabs.addTab(self._build_tab_relations(), "📐 2. Toán Tử OBB")
        self.tabs.addTab(self._build_tab_roi(), "🖼️ 3. ROI OBB")
        self.tabs.addTab(self._build_tab_plc(), "🔌 4. Tín Hiệu PLC")
        body.addWidget(self.tabs, 6)

        root.addLayout(body, 1)

        # Footer buttons
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch()
        btn_cancel = QtWidgets.QPushButton("Hủy Bỏ")
        btn_cancel.setFixedSize(110, 36)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)

        btn_save = QtWidgets.QPushButton("💾 Lưu Cấu Hình OBB")
        btn_save.setFixedSize(175, 36)
        btn_save.setStyleSheet("background:#0f766e; color:#ffffff; border:none; border-radius:6px; font-weight:bold;")
        btn_save.clicked.connect(self._on_save)
        foot.addWidget(btn_save)
        root.addLayout(foot)

    # ------------------------------------------------------------------
    # TAB 1: KIỂM TRA GÓC NGHIÊNG (ANGLE RULES)
    # ------------------------------------------------------------------
    def _build_tab_angles(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        self.tbl_angles = QtWidgets.QTableWidget(0, 6)
        self.tbl_angles.setHorizontalHeaderLabels(["Tên Luật", "Nhãn Áp Dụng", "Dải Góc", "Min (°)", "Max (°)", "Quy Tắc"])
        ang_hdr = self.tbl_angles.horizontalHeader()
        ang_hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for _c in range(1, 6):
            ang_hdr.setSectionResizeMode(_c, QtWidgets.QHeaderView.ResizeToContents)
        ang_hdr.setMinimumSectionSize(70)
        self.tbl_angles.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_angles.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl_angles.verticalHeader().setVisible(False)
        self.tbl_angles.itemSelectionChanged.connect(self._on_angle_row_selected)
        lay.addWidget(self.tbl_angles, 1)

        grp = QtWidgets.QGroupBox("⚙️ Thiết Lập Luật Góc Nghiêng OBB")
        f = QtWidgets.QFormLayout(grp)
        self.txt_ang_name = QtWidgets.QLineEdit()
        self.txt_ang_name.setPlaceholderText("VD: Kiem_Tra_Goc_...")
        f.addRow("Tên Luật:", self.txt_ang_name)

        self.combo_ang_label = QtWidgets.QComboBox()
        self.combo_ang_label.setEditable(True)
        self.combo_ang_label.addItem("ALL")
        for lbl in self.available_labels:
            self.combo_ang_label.addItem(lbl)
        f.addRow("Nhãn Áp Dụng:", self.combo_ang_label)

        self.combo_ang_mode = QtWidgets.QComboBox()
        self.combo_ang_mode.addItem("-90° .. +90° (0° = Nằm ngang)", "SIGNED_90")
        self.combo_ang_mode.addItem("0° .. 180°", "RANGE_180")
        self.combo_ang_mode.currentIndexChanged.connect(self._on_ang_mode_changed)
        f.addRow("Chế Độ Góc:", self.combo_ang_mode)

        rng_row = QtWidgets.QHBoxLayout()
        self.spin_ang_min = QtWidgets.QDoubleSpinBox()
        self.spin_ang_min.setRange(-90.0, 180.0)
        self.spin_ang_min.setDecimals(1)
        self.spin_ang_min.setSuffix("°")
        self.spin_ang_min.setValue(-5.0)

        self.spin_ang_max = QtWidgets.QDoubleSpinBox()
        self.spin_ang_max.setRange(-90.0, 180.0)
        self.spin_ang_max.setDecimals(1)
        self.spin_ang_max.setSuffix("°")
        self.spin_ang_max.setValue(5.0)
        rng_row.addWidget(QtWidgets.QLabel("Từ:"))
        rng_row.addWidget(self.spin_ang_min)
        rng_row.addWidget(QtWidgets.QLabel("Đến:"))
        rng_row.addWidget(self.spin_ang_max)
        f.addRow("Khoảng Góc:", rng_row)

        self.combo_ang_cond = QtWidgets.QComboBox()
        self.combo_ang_cond.addItem("🟢 Trong khoảng [Min..Max] ⇒ OK (Ngoài khoảng ⇒ NG)", "INSIDE_OK")
        self.combo_ang_cond.addItem("🔴 Trong khoảng [Min..Max] ⇒ NG (Ngoài khoảng ⇒ OK)", "INSIDE_NG")
        f.addRow("Phán Định:", self.combo_ang_cond)

        lbl_tip = QtWidgets.QLabel(
            "💡 <b>Mẹo vật đặt thẳng đứng (±90°):</b> Nhập <b>Min = +85°, Max = -85°</b> (Min > Max), "
            "hệ thống tự hiểu là khoảng vắt qua biên ±90° (góc từ +85°..+90° và -90°..-85° đều đạt OK)."
        )
        lbl_tip.setWordWrap(True)
        lbl_tip.setStyleSheet("background:#f0fdfa; border-left:3px solid #0d9488; padding:6px; font-size:9.5pt; color:#134e4a;")
        f.addRow(lbl_tip)

        btn_row = QtWidgets.QHBoxLayout()
        b_add = QtWidgets.QPushButton("➕ Thêm Luật Góc")
        b_add.clicked.connect(self._on_add_angle_rule)
        b_upd = QtWidgets.QPushButton("💾 Cập Nhật Dòng Chọn")
        b_upd.clicked.connect(self._on_update_angle_rule)
        b_del = QtWidgets.QPushButton("🗑️ Xóa Luật")
        b_del.clicked.connect(self._on_del_angle_rule)
        btn_row.addWidget(b_add)
        btn_row.addWidget(b_upd)
        btn_row.addWidget(b_del)
        f.addRow(btn_row)

        lay.addWidget(grp)
        return w

    def _on_ang_mode_changed(self):
        mode = self.combo_ang_mode.currentData() or 'SIGNED_90'
        if mode == 'RANGE_180':
            self.spin_ang_min.setRange(0.0, 180.0)
            self.spin_ang_max.setRange(0.0, 180.0)
        else:
            self.spin_ang_min.setRange(-90.0, 90.0)
            self.spin_ang_max.setRange(-90.0, 90.0)

    def _refresh_angle_table(self):
        self.tbl_angles.setRowCount(len(self.angle_rules))
        for r, item in enumerate(self.angle_rules):
            self.tbl_angles.setItem(r, 0, QtWidgets.QTableWidgetItem(str(item.get('name', ''))))
            self.tbl_angles.setItem(r, 1, QtWidgets.QTableWidgetItem(str(item.get('target_label', 'ALL'))))
            self.tbl_angles.setItem(r, 2, QtWidgets.QTableWidgetItem("0..180°" if item.get('angle_mode') == 'RANGE_180' else "-90..+90°"))
            self.tbl_angles.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{float(item.get('angle_min', -5)):g}°"))
            self.tbl_angles.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{float(item.get('angle_max', 5)):g}°"))
            cond_txt = "Trong=OK" if item.get('condition_mode', 'INSIDE_OK') == 'INSIDE_OK' else "Trong=NG"
            self.tbl_angles.setItem(r, 5, QtWidgets.QTableWidgetItem(cond_txt))

    def _collect_angle_form(self) -> Dict[str, Any]:
        return {
            'id': uuid.uuid4().hex[:6],
            'name': self.txt_ang_name.text().strip() or f"Góc {self.combo_ang_label.currentText().strip()}",
            'enabled': True,
            'target_label': self.combo_ang_label.currentText().strip() or 'ALL',
            'angle_mode': self.combo_ang_mode.currentData() or 'SIGNED_90',
            'angle_min': round(float(self.spin_ang_min.value()), 2),
            'angle_max': round(float(self.spin_ang_max.value()), 2),
            'condition_mode': self.combo_ang_cond.currentData() or 'INSIDE_OK',
        }

    def _on_add_angle_rule(self):
        self.angle_rules.append(self._collect_angle_form())
        self._refresh_angle_table()

    def _on_update_angle_rule(self):
        row = self.tbl_angles.currentRow()
        if 0 <= row < len(self.angle_rules):
            old_id = self.angle_rules[row].get('id', uuid.uuid4().hex[:6])
            upd = self._collect_angle_form()
            upd['id'] = old_id
            self.angle_rules[row] = upd
            self._refresh_angle_table()

    def _on_del_angle_rule(self):
        row = self.tbl_angles.currentRow()
        if 0 <= row < len(self.angle_rules):
            self.angle_rules.pop(row)
            self._refresh_angle_table()

    def _on_angle_row_selected(self):
        row = self.tbl_angles.currentRow()
        if 0 <= row < len(self.angle_rules):
            ar = self.angle_rules[row]
            self.txt_ang_name.setText(str(ar.get('name', '')))
            self.combo_ang_label.setCurrentText(str(ar.get('target_label', 'ALL')))
            idx_m = self.combo_ang_mode.findData(ar.get('angle_mode', 'SIGNED_90'))
            self.combo_ang_mode.setCurrentIndex(idx_m if idx_m >= 0 else 0)
            self._on_ang_mode_changed()
            self.spin_ang_min.setValue(float(ar.get('angle_min', -5.0)))
            self.spin_ang_max.setValue(float(ar.get('angle_max', 5.0)))
            idx_c = self.combo_ang_cond.findData(ar.get('condition_mode', 'INSIDE_OK'))
            self.combo_ang_cond.setCurrentIndex(idx_c if idx_c >= 0 else 0)

    # ------------------------------------------------------------------
    # TAB 2: TOÁN TỬ HÌNH HỌC & GÓC TƯƠNG ĐỐI OBB
    # ------------------------------------------------------------------
    def _build_tab_relations(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        self.tbl_rels = QtWidgets.QTableWidget(0, 6)
        self.tbl_rels.setHorizontalHeaderLabels(["Tên Luật", "Nhãn 1", "Toán Tử", "Nhãn 2 / Hằng", "Ngưỡng", "Khi Thỏa"])
        rel_hdr = self.tbl_rels.horizontalHeader()
        rel_hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for _c in range(1, 6):
            rel_hdr.setSectionResizeMode(_c, QtWidgets.QHeaderView.ResizeToContents)
        rel_hdr.setMinimumSectionSize(70)
        self.tbl_rels.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_rels.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl_rels.verticalHeader().setVisible(False)
        self.tbl_rels.itemSelectionChanged.connect(self._on_rel_row_selected)
        lay.addWidget(self.tbl_rels, 1)

        grp = QtWidgets.QGroupBox("📐 Thiết Lập Toán Tử So Sánh OBB (Góc Tương Đối / Kích Thước / Khoảng Cách)")
        f = QtWidgets.QFormLayout(grp)

        self.txt_rel_name = QtWidgets.QLineEdit()
        self.txt_rel_name.setPlaceholderText("VD: Lech_Goc_CuonCam_vs_Khay")
        f.addRow("Tên Luật:", self.txt_rel_name)

        r1 = QtWidgets.QHBoxLayout()
        self.combo_rel_lbl1 = QtWidgets.QComboBox()
        self.combo_rel_lbl1.setEditable(True)
        for lbl in self.available_labels:
            self.combo_rel_lbl1.addItem(lbl)
        self.combo_rel_p1 = QtWidgets.QComboBox()
        for code, txt in [
            ("ANGLE", "Góc nghiêng (°)"),
            ("OBB_WIDTH", "Chiều dài thực OBB (px)"),
            ("OBB_HEIGHT", "Chiều rộng thực OBB (px)"),
            ("OBB_AREA", "Diện tích OBB (px²)"),
            ("CENTER_X", "Tâm X (px)"),
            ("CENTER_Y", "Tâm Y (px)"),
        ]:
            self.combo_rel_p1.addItem(txt, code)
        r1.addWidget(self.combo_rel_lbl1, 1)
        r1.addWidget(self.combo_rel_p1, 1)
        f.addRow("Đối Tượng 1:", r1)

        self.combo_rel_op = QtWidgets.QComboBox()
        for code, txt in [
            ("ANGLE_DIFF_>", "Lệch góc |∠A - ∠B| > Ngưỡng (°) [mod 180°]"),
            ("ANGLE_DIFF_>=", "Lệch góc |∠A - ∠B| >= Ngưỡng (°) [mod 180°]"),
            ("ANGLE_DIFF_<", "Lệch góc |∠A - ∠B| < Ngưỡng (°) [mod 180°]"),
            ("ANGLE_DIFF_<=", "Lệch góc |∠A - ∠B| <= Ngưỡng (°) [mod 180°]"),
            ("ANGLE_DIFF_BETWEEN", "Lệch góc |∠A - ∠B| trong [Min..Max] (°)"),
            ("DIST_>", "Khoảng cách tâm A-B > Ngưỡng (px)"),
            ("DIST_<", "Khoảng cách tâm A-B < Ngưỡng (px)"),
            ("DIST_BETWEEN", "Khoảng cách tâm A-B trong [Min..Max] (px)"),
            (">", "Thông số 1 > Thông số 2 / Hằng số"),
            (">=", "Thông số 1 >= Thông số 2 / Hằng số"),
            ("<", "Thông số 1 < Thông số 2 / Hằng số"),
            ("<=", "Thông số 1 <= Thông số 2 / Hằng số"),
            ("BETWEEN", "Thông số 1 nằm trong [Min..Max]"),
        ]:
            self.combo_rel_op.addItem(txt, code)
        f.addRow("Toán Tử:", self.combo_rel_op)

        r2 = QtWidgets.QHBoxLayout()
        self.combo_rel_target_type = QtWidgets.QComboBox()
        self.combo_rel_target_type.addItem("So với Nhãn 2", "LABEL")
        self.combo_rel_target_type.addItem("So với Hằng Số", "CONSTANT")
        self.combo_rel_lbl2 = QtWidgets.QComboBox()
        self.combo_rel_lbl2.setEditable(True)
        for lbl in self.available_labels:
            self.combo_rel_lbl2.addItem(lbl)
        self.combo_rel_p2 = QtWidgets.QComboBox()
        for code, txt in [
            ("ANGLE", "Góc nghiêng (°)"),
            ("OBB_WIDTH", "Chiều dài thực (px)"),
            ("OBB_HEIGHT", "Chiều rộng thực (px)"),
            ("OBB_AREA", "Diện tích (px²)"),
        ]:
            self.combo_rel_p2.addItem(txt, code)
        r2.addWidget(self.combo_rel_target_type)
        r2.addWidget(self.combo_rel_lbl2, 1)
        r2.addWidget(self.combo_rel_p2, 1)
        f.addRow("Đối Tượng 2:", r2)

        vals = QtWidgets.QHBoxLayout()
        self.spin_rel_thresh = QtWidgets.QDoubleSpinBox()
        self.spin_rel_thresh.setRange(-100000.0, 100000.0)
        self.spin_rel_thresh.setDecimals(2)
        self.spin_rel_thresh.setValue(5.0)
        self.spin_rel_min = QtWidgets.QDoubleSpinBox()
        self.spin_rel_min.setRange(-100000.0, 100000.0)
        self.spin_rel_min.setDecimals(2)
        self.spin_rel_max = QtWidgets.QDoubleSpinBox()
        self.spin_rel_max.setRange(-100000.0, 100000.0)
        self.spin_rel_max.setDecimals(2)
        self.spin_rel_max.setValue(5.0)
        vals.addWidget(QtWidgets.QLabel("Ngưỡng:"))
        vals.addWidget(self.spin_rel_thresh)
        vals.addWidget(QtWidgets.QLabel("Min:"))
        vals.addWidget(self.spin_rel_min)
        vals.addWidget(QtWidgets.QLabel("Max:"))
        vals.addWidget(self.spin_rel_max)
        f.addRow("Giá Trị:", vals)

        self.combo_rel_res = QtWidgets.QComboBox()
        self.combo_rel_res.addItem("🔴 Thỏa điều kiện ⇒ NG", "NG")
        self.combo_rel_res.addItem("🟢 Thỏa điều kiện ⇒ OK (Không thỏa ⇒ NG)", "OK")
        f.addRow("Kết Quả:", self.combo_rel_res)

        brow = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton("➕ Thêm Toán Tử")
        b1.clicked.connect(self._on_add_rel_rule)
        b2 = QtWidgets.QPushButton("💾 Cập Nhật Dòng Chọn")
        b2.clicked.connect(self._on_update_rel_rule)
        b3 = QtWidgets.QPushButton("🗑️ Xóa Toán Tử")
        b3.clicked.connect(self._on_del_rel_rule)
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addWidget(b3)
        f.addRow(brow)

        lay.addWidget(grp)
        return w

    def _refresh_rel_table(self):
        self.tbl_rels.setRowCount(len(self.relation_rules))
        for r, item in enumerate(self.relation_rules):
            self.tbl_rels.setItem(r, 0, QtWidgets.QTableWidgetItem(str(item.get('name', ''))))
            self.tbl_rels.setItem(r, 1, QtWidgets.QTableWidgetItem(f"{item.get('label_1', '')}.{item.get('param_1', '')}"))
            self.tbl_rels.setItem(r, 2, QtWidgets.QTableWidgetItem(str(item.get('operator', ''))))
            t2 = item.get('label_2', '') if item.get('target_type') == 'LABEL' else 'CONST'
            self.tbl_rels.setItem(r, 3, QtWidgets.QTableWidgetItem(str(t2)))
            op = str(item.get('operator', ''))
            thr = f"{item.get('min_value', 0)}..{item.get('max_value', 0)}" if 'BETWEEN' in op else str(item.get('threshold', 0))
            self.tbl_rels.setItem(r, 4, QtWidgets.QTableWidgetItem(thr))
            self.tbl_rels.setItem(r, 5, QtWidgets.QTableWidgetItem(str(item.get('condition_true_result', 'NG'))))

    def _collect_rel_form(self) -> Dict[str, Any]:
        return {
            'id': uuid.uuid4().hex[:6],
            'name': self.txt_rel_name.text().strip() or f"OBB Rule {len(self.relation_rules) + 1}",
            'enabled': True,
            'label_1': self.combo_rel_lbl1.currentText().strip(),
            'param_1': self.combo_rel_p1.currentData() or 'ANGLE',
            'instance_select_1': 'BEST_CONF',
            'operator': self.combo_rel_op.currentData() or 'ANGLE_DIFF_>',
            'target_type': self.combo_rel_target_type.currentData() or 'LABEL',
            'label_2': self.combo_rel_lbl2.currentText().strip(),
            'param_2': self.combo_rel_p2.currentData() or 'ANGLE',
            'instance_select_2': 'BEST_CONF',
            'threshold': float(self.spin_rel_thresh.value()),
            'min_value': float(self.spin_rel_min.value()),
            'max_value': float(self.spin_rel_max.value()),
            'condition_true_result': self.combo_rel_res.currentData() or 'NG',
        }

    def _on_add_rel_rule(self):
        self.relation_rules.append(self._collect_rel_form())
        self._refresh_rel_table()

    def _on_update_rel_rule(self):
        row = self.tbl_rels.currentRow()
        if 0 <= row < len(self.relation_rules):
            old_id = self.relation_rules[row].get('id', uuid.uuid4().hex[:6])
            upd = self._collect_rel_form()
            upd['id'] = old_id
            self.relation_rules[row] = upd
            self._refresh_rel_table()

    def _on_del_rel_rule(self):
        row = self.tbl_rels.currentRow()
        if 0 <= row < len(self.relation_rules):
            self.relation_rules.pop(row)
            self._refresh_rel_table()

    def _on_rel_row_selected(self):
        row = self.tbl_rels.currentRow()
        if 0 <= row < len(self.relation_rules):
            rr = self.relation_rules[row]
            self.txt_rel_name.setText(str(rr.get('name', '')))
            self.combo_rel_lbl1.setCurrentText(str(rr.get('label_1', '')))
            i1 = self.combo_rel_p1.findData(rr.get('param_1', 'ANGLE'))
            if i1 >= 0:
                self.combo_rel_p1.setCurrentIndex(i1)
            iop = self.combo_rel_op.findData(rr.get('operator', 'ANGLE_DIFF_>'))
            if iop >= 0:
                self.combo_rel_op.setCurrentIndex(iop)
            it = self.combo_rel_target_type.findData(rr.get('target_type', 'LABEL'))
            if it >= 0:
                self.combo_rel_target_type.setCurrentIndex(it)
            self.combo_rel_lbl2.setCurrentText(str(rr.get('label_2', '')))
            i2 = self.combo_rel_p2.findData(rr.get('param_2', 'ANGLE'))
            if i2 >= 0:
                self.combo_rel_p2.setCurrentIndex(i2)
            self.spin_rel_thresh.setValue(float(rr.get('threshold', 5.0)))
            self.spin_rel_min.setValue(float(rr.get('min_value', 0.0)))
            self.spin_rel_max.setValue(float(rr.get('max_value', 5.0)))
            ires = self.combo_rel_res.findData(rr.get('condition_true_result', 'NG'))
            if ires >= 0:
                self.combo_rel_res.setCurrentIndex(ires)

    # ------------------------------------------------------------------
    # TAB 3: VÙNG ROI OBB (4 ĐỈNH ĐA GIÁC + XOAY THEO ANCHOR)
    # ------------------------------------------------------------------
    def _build_tab_roi(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.tbl_roi = QtWidgets.QTableWidget(0, 4)
        self.tbl_roi.setHorizontalHeaderLabels(["Tên Vùng", "Loại Vùng", "Nhãn", "Bám Nhãn / Xoay"])
        roi_hdr = self.tbl_roi.horizontalHeader()
        roi_hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for _c in range(1, 4):
            roi_hdr.setSectionResizeMode(_c, QtWidgets.QHeaderView.ResizeToContents)
        roi_hdr.setMinimumSectionSize(70)
        self.tbl_roi.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_roi.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl_roi.verticalHeader().setVisible(False)
        self.tbl_roi.setFixedHeight(115)
        self.tbl_roi.itemSelectionChanged.connect(self._on_roi_table_selection_changed)
        lay.addWidget(self.tbl_roi)

        name_lay = QtWidgets.QHBoxLayout()
        name_lay.addWidget(QtWidgets.QLabel("Tên Vùng:"))
        self.txt_roi_name = QtWidgets.QLineEdit()
        self.txt_roi_name.textChanged.connect(self._on_roi_field_changed)
        name_lay.addWidget(self.txt_roi_name)
        lay.addLayout(name_lay)

        # Group 1 (Checkable): Điều kiện ROI (Bỏ tích = chỉ Highlight)
        self.grp_roi_rule = QtWidgets.QGroupBox("⚙️ Điều Kiện Kiểm Tra ROI (Bỏ tích nếu chỉ Highlight)")
        self.grp_roi_rule.setCheckable(True)
        self.grp_roi_rule.setChecked(True)
        self.grp_roi_rule.toggled.connect(self._on_roi_field_changed)
        fr = QtWidgets.QFormLayout(self.grp_roi_rule)

        self.combo_roi_type = QtWidgets.QComboBox()
        self.combo_roi_type.addItem("🟢 INSPECTION (Bắt lỗi trong ROI)", "INSPECTION")
        self.combo_roi_type.addItem("🔴 EXCLUSION (Bỏ qua lỗi / Mask)", "EXCLUSION")
        self.combo_roi_type.addItem("🔵 PRESENCE (Đếm số lượng trong ROI)", "PRESENCE")
        self.combo_roi_type.currentIndexChanged.connect(self._on_roi_field_changed)
        fr.addRow("Kiểu Vùng:", self.combo_roi_type)

        self.combo_roi_label = QtWidgets.QComboBox()
        self.combo_roi_label.setEditable(True)
        self.combo_roi_label.addItem("ALL")
        for lbl in self.available_labels:
            self.combo_roi_label.addItem(lbl)
        self.combo_roi_label.currentTextChanged.connect(self._on_roi_field_changed)
        fr.addRow("Nhãn Chỉ Định:", self.combo_roi_label)

        self.combo_roi_pos = QtWidgets.QComboBox()
        self.combo_roi_pos.addItem("🔷 Bất kỳ đỉnh/cạnh OBB chạm ROI (Khuyên dùng)", "POLYGON_ANY")
        self.combo_roi_pos.addItem("🎯 Tâm OBB (cx, cy) nằm trong ROI", "CENTER")
        self.combo_roi_pos.addItem("⬜ Toàn bộ 4 đỉnh OBB nằm trọn trong ROI", "POLYGON_ALL")
        self.combo_roi_pos.currentIndexChanged.connect(self._on_roi_field_changed)
        fr.addRow("Kiểu Khớp OBB:", self.combo_roi_pos)

        self.combo_roi_ex_scope = QtWidgets.QComboBox()
        self.combo_roi_ex_scope.addItem("🔴 Bỏ qua OBB BÊN TRONG ROI", "INSIDE")
        self.combo_roi_ex_scope.addItem("🟣 Bỏ qua OBB BÊN NGOÀI ROI", "OUTSIDE")
        self.combo_roi_ex_scope.currentIndexChanged.connect(self._on_roi_field_changed)
        fr.addRow("Phạm Vi Mask:", self.combo_roi_ex_scope)

        pres_row = QtWidgets.QHBoxLayout()
        self.combo_roi_role = QtWidgets.QComboBox()
        self.combo_roi_role.addItem("🟢 Nhãn OK", "OK_LABEL")
        self.combo_roi_role.addItem("🔴 Nhãn NG", "NG_LABEL")
        self.combo_roi_role.currentIndexChanged.connect(self._on_roi_field_changed)
        self.combo_roi_op = QtWidgets.QComboBox()
        for op_s, op_t in [("!=", "Khác (!=)"), (">", "Lớn hơn (>)"), ("<", "Bé hơn (<)"), (">=", ">="), ("<=", "<=")]:
            self.combo_roi_op.addItem(op_t, op_s)
        self.combo_roi_op.currentIndexChanged.connect(self._on_roi_field_changed)
        self.spin_roi_cnt = QtWidgets.QSpinBox()
        self.spin_roi_cnt.setRange(0, 1000)
        self.spin_roi_cnt.setValue(1)
        self.spin_roi_cnt.valueChanged.connect(self._on_roi_field_changed)
        pres_row.addWidget(self.combo_roi_role)
        pres_row.addWidget(self.combo_roi_op)
        pres_row.addWidget(self.spin_roi_cnt)
        fr.addRow("PRESENCE (NG khi):", pres_row)
        lay.addWidget(self.grp_roi_rule)

        # Group 2 (Độc lập): ROI Follow Label + Follow Rotation
        self.grp_roi_follow = QtWidgets.QGroupBox("🎯 OBB ROI Follow Label & Tự Xoay Theo Góc Anchor")
        ff = QtWidgets.QFormLayout(self.grp_roi_follow)

        self.chk_roi_follow = QtWidgets.QCheckBox("🎯 Bật bám theo nhãn định vị OBB")
        self.chk_roi_follow.toggled.connect(self._on_roi_field_changed)
        ff.addRow("Định Vị:", self.chk_roi_follow)

        self.combo_roi_anchor = QtWidgets.QComboBox()
        self.combo_roi_anchor.setEditable(True)
        for lbl in self.available_labels:
            self.combo_roi_anchor.addItem(lbl)
        self.combo_roi_anchor.currentTextChanged.connect(self._on_roi_field_changed)
        ff.addRow("Nhãn Anchor:", self.combo_roi_anchor)

        self.combo_roi_fmode = QtWidgets.QComboBox()
        self.combo_roi_fmode.addItem("Giữ khoảng cách tương đối (Offset từ tâm nhãn)", "OFFSET")
        self.combo_roi_fmode.addItem("Tâm nhãn (Trùng tâm với nhãn)", "CENTER")
        self.combo_roi_fmode.addItem("Khớp nguyên khung xoay 4 đỉnh OBB của Anchor", "BBOX")
        self.combo_roi_fmode.currentIndexChanged.connect(self._on_roi_field_changed)
        ff.addRow("Kiểu Khớp:", self.combo_roi_fmode)

        self.chk_roi_follow_rot = QtWidgets.QCheckBox("🔄 Tự xoay vùng ROI (và khoảng cách Offset) theo góc nghiêng của nhãn Anchor")
        self.chk_roi_follow_rot.setChecked(True)
        self.chk_roi_follow_rot.toggled.connect(self._on_roi_field_changed)
        ff.addRow("Xoay Theo Góc:", self.chk_roi_follow_rot)

        off_row = QtWidgets.QHBoxLayout()
        self.spin_roi_dx = QtWidgets.QDoubleSpinBox()
        self.spin_roi_dx.setRange(-1.0, 1.0)
        self.spin_roi_dx.setDecimals(4)
        self.spin_roi_dx.setSingleStep(0.005)
        self.spin_roi_dx.setPrefix("ΔX: ")
        self.spin_roi_dx.valueChanged.connect(self._on_roi_field_changed)
        self.spin_roi_dy = QtWidgets.QDoubleSpinBox()
        self.spin_roi_dy.setRange(-1.0, 1.0)
        self.spin_roi_dy.setDecimals(4)
        self.spin_roi_dy.setSingleStep(0.005)
        self.spin_roi_dy.setPrefix("ΔY: ")
        self.spin_roi_dy.valueChanged.connect(self._on_roi_field_changed)
        self.spin_roi_ref_ang = QtWidgets.QDoubleSpinBox()
        self.spin_roi_ref_ang.setRange(-90.0, 180.0)
        self.spin_roi_ref_ang.setDecimals(1)
        self.spin_roi_ref_ang.setPrefix("θ₀: ")
        self.spin_roi_ref_ang.setSuffix("°")
        self.spin_roi_ref_ang.valueChanged.connect(self._on_roi_field_changed)
        off_row.addWidget(self.spin_roi_dx)
        off_row.addWidget(self.spin_roi_dy)
        off_row.addWidget(self.spin_roi_ref_ang)
        ff.addRow("Offset & Góc Mẫu:", off_row)

        pbtn_row = QtWidgets.QHBoxLayout()
        self.btn_pick_anc = QtWidgets.QPushButton("📍 Chấm Tâm Mẫu")
        self.btn_pick_anc.setCheckable(True)
        self.btn_pick_anc.toggled.connect(lambda c: self.canvas.set_pick_anchor_mode(c))
        self.btn_auto_anc = QtWidgets.QPushButton("🤖 Tự Detect Tâm & Góc Mẫu")
        self.btn_auto_anc.clicked.connect(self._on_auto_detect_anchor_obb)
        pbtn_row.addWidget(self.btn_pick_anc)
        pbtn_row.addWidget(self.btn_auto_anc)
        ff.addRow("Lấy Mốc Mẫu:", pbtn_row)

        lay.addWidget(self.grp_roi_follow)
        lay.addStretch()
        scroll.setWidget(w)
        return scroll

    # ------------------------------------------------------------------
    # TAB 4: TÍN HIỆU PLC & MÔ TẢ
    # ------------------------------------------------------------------
    def _build_tab_plc(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)

        grp = QtWidgets.QGroupBox("🔌 Cấu Hình Thanh Ghi PLC & Phán Định Chung Cho Task OBB")
        f = QtWidgets.QFormLayout(grp)

        self.txt_plc_reg = QtWidgets.QLineEdit()
        self.txt_plc_reg.setPlaceholderText("Để trống nếu không gửi thanh ghi riêng")
        f.addRow("Thanh ghi PLC:", self.txt_plc_reg)

        self.spin_plc_state = QtWidgets.QSpinBox()
        self.spin_plc_state.setRange(-32768, 65535)
        self.spin_plc_state.setValue(1)
        f.addRow("Value State:", self.spin_plc_state)

        self.spin_plc_ok = QtWidgets.QSpinBox()
        self.spin_plc_ok.setRange(-32768, 65535)
        self.spin_plc_ok.setValue(1)
        f.addRow("Value OK:", self.spin_plc_ok)

        self.spin_plc_ng = QtWidgets.QSpinBox()
        self.spin_plc_ng.setRange(-32768, 65535)
        self.spin_plc_ng.setValue(0)
        f.addRow("Value NG:", self.spin_plc_ng)

        self.combo_action_fail = QtWidgets.QComboBox()
        self.combo_action_fail.addItems(["NG", "WARNING", "IGNORE"])
        f.addRow("Phán Định Khi Lỗi:", self.combo_action_fail)

        self.txt_desc = QtWidgets.QLineEdit()
        self.txt_desc.setPlaceholderText("Ghi chú cấu hình OBB...")
        f.addRow("Mô tả:", self.txt_desc)

        lay.addWidget(grp)
        lay.addStretch()
        return w

    # ------------------------------------------------------------------
    # ĐỒNG BỘ DỮ LIỆU & PREVIEW OBB
    # ------------------------------------------------------------------
    def _load_data(self):
        self.txt_task_name.setText(str(self.task_data.get('task_name') or f"OBB_Inspector_Model_{self.model_id}"))
        self.chk_enabled.setChecked(bool(self.task_data.get('enabled', True)))

        disp = str(self.rule_data.get('angle_display_mode') or 'SIGNED_90').upper()
        idx_d = self.combo_angle_display.findData(disp)
        self.combo_angle_display.setCurrentIndex(idx_d if idx_d >= 0 else 0)

        self.txt_plc_reg.setText(str(self.task_data.get('assign_register') or ''))
        self.spin_plc_state.setValue(int(self.task_data.get('value_state', self.task_data.get('Value_State', 1)) or 1))
        self.spin_plc_ok.setValue(int(self.task_data.get('value_bit_on', self.task_data.get('value_ok', 1)) or 1))
        self.spin_plc_ng.setValue(int(self.task_data.get('value_bit_off', self.task_data.get('value_ng', 0)) or 0))
        idx_act = self.combo_action_fail.findText(str(self.task_data.get('action_on_fail') or 'NG'))
        if idx_act >= 0:
            self.combo_action_fail.setCurrentIndex(idx_act)
        self.txt_desc.setText(str(self.rule_data.get('description') or ''))

        self._refresh_angle_table()
        self._refresh_rel_table()
        self.canvas.set_zones(list(self.rule_data.get('roi_zones') or []))

    def _refresh_roi_table(self):
        zones = self.canvas.get_zones()
        self.tbl_roi.blockSignals(True)
        self.tbl_roi.setRowCount(len(zones))
        for r, z in enumerate(zones):
            self.tbl_roi.setItem(r, 0, QtWidgets.QTableWidgetItem(str(z.get('name', ''))))
            if not bool(z.get('rule_enabled', True)):
                t_disp = "✨ HIGHLIGHT"
            else:
                zt = str(z.get('zone_type', 'INSPECTION')).upper()
                t_disp = zt
            self.tbl_roi.setItem(r, 1, QtWidgets.QTableWidgetItem(t_disp))
            self.tbl_roi.setItem(r, 2, QtWidgets.QTableWidgetItem(str(z.get('target_label', 'ALL'))))
            if z.get('follow_label_enabled'):
                rot = " + Xoay" if z.get('follow_rotation') else ""
                f_disp = f"🎯 {z.get('anchor_label', '')} ({z.get('follow_mode', 'OFFSET')}{rot})"
            else:
                f_disp = "— Cố định"
            self.tbl_roi.setItem(r, 3, QtWidgets.QTableWidgetItem(f_disp))
        if 0 <= self.canvas.selected_idx < len(zones):
            self.tbl_roi.selectRow(self.canvas.selected_idx)
        self.tbl_roi.blockSignals(False)

    def _on_roi_table_selection_changed(self):
        rows = self.tbl_roi.selectionModel().selectedRows()
        if rows:
            self.canvas.select_zone(rows[0].row())

    def _on_roi_selected(self, idx: int):
        self._refresh_roi_table()
        zones = self.canvas.get_zones()
        if not (0 <= idx < len(zones)):
            if self.btn_pick_anc.isChecked():
                self.btn_pick_anc.setChecked(False)
            self.canvas.set_pick_anchor_mode(False)
            self.txt_roi_name.setEnabled(False)
            self.grp_roi_rule.setEnabled(False)
            self.grp_roi_follow.setEnabled(False)
            return

        self._updating_roi_form = True
        z = zones[idx]
        self.txt_roi_name.setEnabled(True)
        self.grp_roi_rule.setEnabled(True)
        self.grp_roi_follow.setEnabled(True)

        self.txt_roi_name.setText(str(z.get('name', '')))
        self.grp_roi_rule.setChecked(bool(z.get('rule_enabled', True)))

        i_t = self.combo_roi_type.findData(str(z.get('zone_type', 'INSPECTION')).upper())
        self.combo_roi_type.setCurrentIndex(i_t if i_t >= 0 else 0)
        self.combo_roi_label.setCurrentText(str(z.get('target_label', 'ALL')))
        i_p = self.combo_roi_pos.findData(str(z.get('position_mode', 'POLYGON_ANY')).upper())
        self.combo_roi_pos.setCurrentIndex(i_p if i_p >= 0 else 0)
        i_ex = self.combo_roi_ex_scope.findData(str(z.get('exclusion_scope', 'INSIDE')).upper())
        self.combo_roi_ex_scope.setCurrentIndex(i_ex if i_ex >= 0 else 0)
        i_rl = self.combo_roi_role.findData(str(z.get('target_role', 'OK_LABEL')).upper())
        self.combo_roi_role.setCurrentIndex(i_rl if i_rl >= 0 else 0)
        i_op = self.combo_roi_op.findData(str(z.get('count_operator', '<')))
        self.combo_roi_op.setCurrentIndex(i_op if i_op >= 0 else 2)
        self.spin_roi_cnt.setValue(int(z.get('target_count', 1)))

        self.chk_roi_follow.setChecked(bool(z.get('follow_label_enabled', False)))
        self.combo_roi_anchor.setCurrentText(str(z.get('anchor_label', '')))
        i_fm = self.combo_roi_fmode.findData(str(z.get('follow_mode', 'OFFSET')).upper())
        self.combo_roi_fmode.setCurrentIndex(i_fm if i_fm >= 0 else 0)
        self.chk_roi_follow_rot.setChecked(bool(z.get('follow_rotation', True)))
        self.spin_roi_dx.setValue(float(z.get('offset_dx', 0.0) or 0.0))
        self.spin_roi_dy.setValue(float(z.get('offset_dy', 0.0) or 0.0))
        self.spin_roi_ref_ang.setValue(float(z.get('anchor_ref_angle', 0.0) or 0.0))
        self._update_roi_control_states()
        self._updating_roi_form = False

    def _update_roi_control_states(self):
        zt = self.combo_roi_type.currentData() or 'INSPECTION'
        self.combo_roi_ex_scope.setEnabled(zt == 'EXCLUSION')
        self.combo_roi_role.setEnabled(zt == 'PRESENCE')
        self.combo_roi_op.setEnabled(zt == 'PRESENCE')
        self.spin_roi_cnt.setEnabled(zt == 'PRESENCE')

        is_f = self.chk_roi_follow.isChecked()
        fmode = self.combo_roi_fmode.currentData() or 'OFFSET'
        self.combo_roi_anchor.setEnabled(is_f)
        self.combo_roi_fmode.setEnabled(is_f)
        self.chk_roi_follow_rot.setEnabled(is_f and fmode in ('OFFSET', 'CENTER'))
        is_off = is_f and fmode == 'OFFSET'
        self.spin_roi_dx.setEnabled(is_off)
        self.spin_roi_dy.setEnabled(is_off)
        self.spin_roi_ref_ang.setEnabled(is_f and self.chk_roi_follow_rot.isChecked())
        self.btn_pick_anc.setEnabled(is_off)
        self.btn_auto_anc.setEnabled(is_f)

    def _on_roi_field_changed(self, *_args):
        if self._updating_roi_form:
            return
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if not (0 <= idx < len(zones)):
            return
        z = zones[idx]
        z['name'] = self.txt_roi_name.text().strip() or f"OBB ROI {idx + 1}"
        z['rule_enabled'] = self.grp_roi_rule.isChecked()
        z['zone_type'] = self.combo_roi_type.currentData() or 'INSPECTION'
        z['target_label'] = self.combo_roi_label.currentText().strip() or 'ALL'
        z['position_mode'] = self.combo_roi_pos.currentData() or 'POLYGON_ANY'
        z['exclusion_scope'] = self.combo_roi_ex_scope.currentData() or 'INSIDE'
        z['target_role'] = self.combo_roi_role.currentData() or 'OK_LABEL'
        z['count_operator'] = self.combo_roi_op.currentData() or '<'
        z['target_count'] = int(self.spin_roi_cnt.value())
        z['follow_label_enabled'] = self.chk_roi_follow.isChecked()
        z['anchor_label'] = self.combo_roi_anchor.currentText().strip()
        z['follow_mode'] = self.combo_roi_fmode.currentData() or 'OFFSET'
        z['follow_rotation'] = self.chk_roi_follow_rot.isChecked()
        z['offset_dx'] = round(float(self.spin_roi_dx.value()), 4)
        z['offset_dy'] = round(float(self.spin_roi_dy.value()), 4)
        z['anchor_ref_angle'] = round(float(self.spin_roi_ref_ang.value()), 2)
        rect = z['rect']
        cx = (rect[0] + rect[2]) / 2.0
        cy = (rect[1] + rect[3]) / 2.0
        z['anchor_ref_pos'] = [
            round(max(0.0, min(1.0, cx - z['offset_dx'])), 4),
            round(max(0.0, min(1.0, cy - z['offset_dy'])), 4),
        ]
        self._update_roi_control_states()
        self.canvas.update()
        self._refresh_roi_table()

    def _on_roi_zones_changed(self):
        self._refresh_roi_table()
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if 0 <= idx < len(zones):
            z = zones[idx]
            self._updating_roi_form = True
            self.spin_roi_dx.setValue(float(z.get('offset_dx', 0.0) or 0.0))
            self.spin_roi_dy.setValue(float(z.get('offset_dy', 0.0) or 0.0))
            self._updating_roi_form = False

    def _on_anchor_ref_picked(self, dx: float, dy: float):
        self._updating_roi_form = True
        self.btn_pick_anc.setChecked(False)
        self.spin_roi_dx.setValue(dx)
        self.spin_roi_dy.setValue(dy)
        self._updating_roi_form = False

    def _on_load_sample_image(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Chọn Ảnh Mẫu OBB", "", "Hình Ảnh (*.png *.jpg *.jpeg *.bmp);;Tất cả (*.*)"
        )
        if path:
            if not self.canvas.load_image_from_path(path):
                QtWidgets.QMessageBox.warning(self, "Lỗi", "Không thể đọc tệp ảnh đã chọn.")

    def _find_loaded_obb_model(self):
        """Tìm đối tượng YOLO OBB đang nạp trong Process_Model cho (camera_id, model_id)."""
        try:
            from module_3.handle_option_models import Process_Model
            cam_num = str(self.camera_id).lower().replace("camera-", "").replace("built-in-", "").strip()
            mod_num = str(self.model_id).lower().replace("model-", "").replace("model", "").strip()
            for attr in ('dict_processors', 'dict_loaded_models', 'loaded_models'):
                store = getattr(Process_Model, attr, None)
                if isinstance(store, dict):
                    for k, v in store.items():
                        if isinstance(k, (tuple, list)) and len(k) >= 2:
                            ck = str(k[0]).lower().replace("camera-", "").replace("built-in-", "").strip()
                            mk = str(k[1]).lower().replace("model-", "").replace("model", "").strip()
                            if ck == cam_num and mk == mod_num and v is not None:
                                mdl = getattr(v, 'model_loader', None) or getattr(v, 'model', v)
                                if mdl is not None and hasattr(mdl, 'predict'):
                                    return mdl
        except Exception as e:
            _log.debug("_find_loaded_obb_model error: %s", e)
        return None

    def _run_obb_on_canvas_pixmap(self) -> List[Dict[str, Any]]:
        if self.canvas.pixmap is None or self.canvas.pixmap.isNull():
            return []
        yolo_model = self._find_loaded_obb_model()
        if yolo_model is None:
            return []
        qimg = self.canvas.pixmap.toImage().convertToFormat(QImage.Format_RGB888)
        w, h = qimg.width(), qimg.height()
        ptr = qimg.bits()
        ptr.setsize(qimg.byteCount())
        img_rgb = np.array(ptr, dtype=np.uint8).reshape((h, qimg.bytesPerLine()))[:, :w * 3].reshape((h, w, 3)).copy()
        img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

        results = yolo_model.predict(img_bgr, verbose=False)
        out = []
        if results and getattr(results[0], 'obb', None) is not None and len(results[0].obb) > 0:
            r0 = results[0]
            obb = r0.obb
            names = getattr(r0, 'names', None) or getattr(yolo_model, 'names', {})
            xywhr = obb.xywhr.cpu().numpy()
            pts_all = obb.xyxyxyxy.cpu().numpy()
            cls_all = obb.cls.cpu().numpy()
            conf_all = obb.conf.cpu().numpy()
            for i in range(len(cls_all)):
                cid = int(cls_all[i])
                cname = str(names.get(cid, cid) if isinstance(names, dict) else names[cid])
                cx, cy, rw, rh, r_rad = [float(v) for v in xywhr[i]]
                ang_s, ang_180, lw, sh = normalize_obb_angle_deg(rw, rh, r_rad)
                out.append({
                    'label': cname, 'conf': float(conf_all[i]),
                    'cx': cx, 'cy': cy, 'obb_w': lw, 'obb_h': sh,
                    'angle_deg': ang_s, 'angle_180': ang_180,
                    'obb_pts': [[float(p[0]), float(p[1])] for p in pts_all[i]],
                })
        return out

    def _on_preview_detect_obb(self):
        if self.canvas.pixmap is None or self.canvas.pixmap.isNull():
            QtWidgets.QMessageBox.information(self, "Chưa có ảnh mẫu", "Vui lòng nhấn '📂 Tải Ảnh Mẫu' trước.")
            return
        obbs = self._run_obb_on_canvas_pixmap()
        self.canvas.set_preview_obbs(obbs)
        if not obbs:
            QtWidgets.QMessageBox.information(
                self, "Kết quả Detect Thử OBB",
                "Không phát hiện đối tượng OBB nào (hoặc Model OBB chưa được nạp trên tab Model này)."
            )
            return
        summary = ", ".join(f"{o['label']} ({o['angle_deg']:+.1f}°, {int(o['obb_w'])}x{int(o['obb_h'])})" for o in obbs[:6])
        self.lbl_canvas_info.setText(f"✅ Phát hiện {len(obbs)} OBB: {summary}")

    def _on_auto_detect_anchor_obb(self):
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if not (0 <= idx < len(zones)):
            return
        obbs = self._run_obb_on_canvas_pixmap()
        self.canvas.set_preview_obbs(obbs)
        anchor_lbl = self.combo_roi_anchor.currentText().strip().lower()
        matched = [o for o in obbs if o['label'].lower() == anchor_lbl]
        if not matched:
            QtWidgets.QMessageBox.information(
                self, "Chưa tìm thấy nhãn Anchor",
                f"Không tìm thấy nhãn OBB '{self.combo_roi_anchor.currentText().strip()}' trên ảnh mẫu.\n"
                "Bạn có thể bấm '📍 Chấm Tâm Mẫu' và nhập góc mẫu θ₀ thủ công."
            )
            return
        best = max(matched, key=lambda o: o['conf'])
        pw = max(1.0, float(self.canvas.pixmap.width()))
        ph = max(1.0, float(self.canvas.pixmap.height()))
        z = zones[idx]
        z['anchor_ref_pos'] = [round(best['cx'] / pw, 4), round(best['cy'] / ph, 4)]
        z['anchor_ref_angle'] = round(best['angle_deg'], 2)
        self.canvas._sync_zone_offset_from_rect(z)
        self._updating_roi_form = True
        self.spin_roi_dx.setValue(float(z.get('offset_dx', 0.0)))
        self.spin_roi_dy.setValue(float(z.get('offset_dy', 0.0)))
        self.spin_roi_ref_ang.setValue(float(z['anchor_ref_angle']))
        self._updating_roi_form = False
        self.canvas.update()
        self._refresh_roi_table()
        QtWidgets.QMessageBox.information(
            self, "Đã lấy mốc OBB Anchor",
            f"Đã tự động lấy tâm & góc mẫu của '{best['label']}':\n"
            f"• Offset: ΔX={z['offset_dx']:+.4f}, ΔY={z['offset_dy']:+.4f}\n"
            f"• Góc mẫu θ₀ = {z['anchor_ref_angle']:+.1f}°"
        )

    def _on_save(self):
        task_name = self.txt_task_name.text().strip()
        if not task_name:
            QtWidgets.QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập Tên Task OBB!")
            return

        task_data = {
            'id': self.task_data.get('id'),
            'camera_id': self.camera_id,
            'model_id': self.model_id,
            'task_name': task_name,
            'task_type': 'OBB_INSPECTION',
            'logic_mode': 'ALL_PASS',
            'action_on_fail': self.combo_action_fail.currentText(),
            'enabled': self.chk_enabled.isChecked(),
            'assign_register': self.txt_plc_reg.text().strip(),
            'value_state': self.spin_plc_state.value(),
            'value_bit_on': self.spin_plc_ok.value(),
            'value_ok': self.spin_plc_ok.value(),
            'value_bit_off': self.spin_plc_ng.value(),
            'value_ng': self.spin_plc_ng.value(),
        }
        rule_data = {
            'angle_display_mode': self.combo_angle_display.currentData() or 'SIGNED_90',
            'angle_rules': self.angle_rules,
            'relation_rules': self.relation_rules,
            'roi_zones': self.canvas.get_zones(),
            'description': self.txt_desc.text().strip(),
        }

        saved_id = save_obb_task_and_rule(self.cursor, self.connection, task_data, rule_data)
        if not saved_id:
            QtWidgets.QMessageBox.critical(self, "Lỗi Database", "Không thể lưu cấu hình Task OBB vào cơ sở dữ liệu!")
            return
        task_data['id'] = saved_id

        # Đồng bộ tức thì vào bộ nhớ RAM Process_Model.dict_active_tasks cho riêng Model này
        try:
            from module_3.handle_option_models import Process_Model
            cam_str = str(self.camera_id).lower().replace("camera-", "").replace("built-in-", "").strip()
            mod_str = str(self.model_id).lower().replace("model-", "").replace("model", "").strip()
            if hasattr(Process_Model, 'dict_active_tasks') and isinstance(Process_Model.dict_active_tasks, dict):
                for km, tlist in Process_Model.dict_active_tasks.items():
                    if isinstance(km, (tuple, list)) and len(km) >= 2:
                        ck = str(km[0]).lower().replace("camera-", "").replace("built-in-", "").strip()
                        mk = str(km[1]).lower().replace("model-", "").replace("model", "").strip()
                        if ck == cam_str and mk == mod_str and isinstance(tlist, list):
                            found = False
                            for mem_t in tlist:
                                if mem_t.get('id') == saved_id:
                                    mem_t.update(task_data)
                                    mem_t['obb_rule'] = rule_data
                                    found = True
                                    break
                            if not found:
                                nt = dict(task_data)
                                nt['obb_rule'] = rule_data
                                tlist.append(nt)
        except Exception as e:
            _log.warning("Lỗi đồng bộ RAM Process_Model cho OBB Task: %s", e)

        QtWidgets.QMessageBox.information(
            self, "Thành Công",
            f"Đã lưu thành công Task OBB '{task_name}' (ID: {saved_id})!\n"
            f"• {len(self.angle_rules)} luật góc | {len(self.relation_rules)} toán tử OBB | {len(self.canvas.get_zones())} vùng ROI OBB."
        )
        self.accept()
