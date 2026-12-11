# -*- coding: utf-8 -*-
"""
Module: seg_task_dialog.py
Mục đích: Cửa sổ giao diện All-in-One cho Card 5 — Segmentation Inspector Studio (SEG_INSPECTION).
Độc lập hoàn toàn với các dialog Bounding Box và OBB cũ.
Tích hợp đầy đủ trong 1 cửa sổ duy nhất:
  - Bên trái: Interactive Mask Canvas (tải ảnh mẫu, tự detect thử Segmentation xem diện tích thực px²,
    vẽ/kéo/co giãn vùng ROI Mask, chấm tâm Anchor mẫu).
  - Bên phải: 4 Tab chuyên biệt:
      1. 📏 Diện Tích & Hình Dạng Mask (SINGLE_AREA, TOTAL_AREA, PERIMETER, FILL_RATIO, CIRCULARITY)
      2. 📊 So Sánh Diện Tích & Che Phủ (S(A) op S(B)/k, A che phủ B %, A nằm trong B %, Tràn ngoài B, Overlap, IoU)
      3. 🖼️ Vùng ROI Cho Mask (MASK_ANY / MASK_PCT % / MASK_ALL / CENTER + Follow Anchor Offset)
      4. 🎨 Hiển Thị Overlay & 🔌 Thanh Ghi PLC
"""

import math
import uuid
from typing import Optional, List, Dict, Any

import cv2
import numpy as np
from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QPen, QBrush, QColor, QFont, QImage, QPixmap, QPolygonF

from app_logger.app_logger import get_logger
from module_3.seg_task_db import save_seg_task_and_rule, default_seg_rule_data
from module_3.seg_task_engine import compute_polygon_metrics

_log = get_logger('module_3.seg_task_dialog')


class SegZoneCanvasWidget(QtWidgets.QWidget):
    """Canvas trực quan hỗ trợ tải ảnh mẫu, preview đa giác Mask, vẽ/chỉnh sửa vùng ROI Mask và chấm tâm mẫu."""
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
        self.preview_masks: List[Dict[str, Any]] = []

        self._mode = 'IDLE'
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
        self.preview_masks = []
        self.update()
        return True

    def set_preview_masks(self, masks: List[Dict[str, Any]]):
        self.preview_masks = list(masks or [])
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
                z_copy['name'] = f"Seg ROI {idx + 1}"
            rect = z_copy.get('rect', [0.1, 0.1, 0.5, 0.5])
            if not isinstance(rect, (list, tuple)) or len(rect) != 4:
                rect = [0.1, 0.1, 0.5, 0.5]
            z_copy['rect'] = [float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])]
            z_copy.setdefault('rule_enabled', True)
            z_copy.setdefault('zone_type', 'INSPECTION')
            z_copy.setdefault('exclusion_scope', 'INSIDE')
            z_copy.setdefault('target_label', 'ALL')
            z_copy.setdefault('position_mode', 'MASK_ANY')
            z_copy.setdefault('min_overlap_pct', 10.0)
            z_copy.setdefault('target_role', 'OK_LABEL')
            z_copy.setdefault('count_operator', '<')
            z_copy.setdefault('target_count', 1)
            z_copy.setdefault('follow_label_enabled', False)
            z_copy.setdefault('anchor_label', '')
            z_copy.setdefault('follow_mode', 'OFFSET')
            z_copy.setdefault('offset_dx', 0.0)
            z_copy.setdefault('offset_dy', 0.0)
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
            'name': f"Seg ROI {idx}",
            'rule_enabled': True,
            'zone_type': zone_type,
            'exclusion_scope': 'INSIDE',
            'target_label': 'ALL',
            'position_mode': 'MASK_ANY',
            'min_overlap_pct': 10.0,
            'target_role': 'OK_LABEL',
            'count_operator': '<',
            'target_count': 1,
            'rect': [round(x1, 4), round(y1, 4), round(min(0.95, x1 + 0.3), 4), round(min(0.95, y1 + 0.3), 4)],
            'follow_label_enabled': False,
            'anchor_label': default_anchor,
            'follow_mode': 'OFFSET',
            'offset_dx': 0.0,
            'offset_dy': 0.0,
            'anchor_ref_pos': [round(x1 + 0.15, 4), round(y1 + 0.15, 4)],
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
        cx, cy = (rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0
        return (
            max(0.0, min(1.0, cx - float(z.get('offset_dx', 0.0) or 0.0))),
            max(0.0, min(1.0, cy - float(z.get('offset_dy', 0.0) or 0.0))),
        )

    def _sync_zone_offset_from_rect(self, z: Dict[str, Any]):
        if not z.get('follow_label_enabled') or str(z.get('follow_mode') or '').upper() != 'OFFSET':
            return
        ax, ay = self._get_zone_anchor_ref(z)
        rect = z['rect']
        z['offset_dx'] = round((rect[0] + rect[2]) / 2.0 - ax, 4)
        z['offset_dy'] = round((rect[1] + rect[3]) / 2.0 - ay, 4)

    def _get_handles(self, rect_norm: List[float]) -> Dict[str, QPointF]:
        p1 = self._norm_to_widget(rect_norm[0], rect_norm[1])
        p2 = self._norm_to_widget(rect_norm[2], rect_norm[3])
        mx, my = (p1.x() + p2.x()) / 2.0, (p1.y() + p2.y()) / 2.0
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
                "📷 Nhấn '📂 Tải Ảnh Mẫu' rồi bấm '🤖 Detect Thử Seg'\n"
                "để xem trực tiếp vùng Mask & diện tích thực (px²)."
            )

        # Vẽ preview Masks nếu đã detect thử
        if self.preview_masks and self.pixmap and not self.pixmap.isNull():
            pw, ph = max(1, self.pixmap.width()), max(1, self.pixmap.height())
            for m in self.preview_masks:
                pts = m.get('mask_poly') or []
                if len(pts) >= 3:
                    qpoly = QPolygonF([self._norm_to_widget(p[0] / pw, p[1] / ph) for p in pts])
                    painter.setPen(QPen(QColor("#e879f9"), 2))
                    painter.setBrush(QBrush(QColor(232, 121, 249, 75)))
                    painter.drawPolygon(qpoly)
                    cx_w = self._norm_to_widget(m['cx'] / pw, m['cy'] / ph)
                    painter.setPen(QColor("#fdf4ff"))
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    painter.drawText(
                        int(cx_w.x()) + 4, int(cx_w.y()) - 4,
                        f"{m['label']} S={int(m['mask_area'])}px²"
                    )

        # Vẽ vùng ROI Mask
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

            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.setPen(QColor("#ffffff"))
            tag = z.get('name', f'Seg ROI {idx + 1}')
            if z.get('follow_label_enabled'):
                tag += f" [🎯 {z.get('anchor_label', '')}]"
            painter.drawText(int(qrect.left()) + 5, int(qrect.top()) + 16, tag)

            if idx == self.selected_idx:
                painter.setBrush(QBrush(QColor("#ffffff")))
                painter.setPen(QPen(base_c, 2))
                hs = self.HANDLE_SIZE
                for hp in self._get_handles(r).values():
                    painter.drawRect(QRectF(hp.x() - hs / 2, hp.y() - hs / 2, hs, hs))

                if z.get('follow_label_enabled') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                    ax, ay = self._get_zone_anchor_ref(z)
                    ap = self._norm_to_widget(ax, ay)
                    cp = qrect.center()
                    painter.setPen(QPen(QColor("#facc15"), 2, Qt.DashLine))
                    painter.drawLine(ap, cp)
                    painter.setBrush(QBrush(QColor("#facc15")))
                    painter.setPen(QPen(QColor("#be123c"), 2))
                    painter.drawEllipse(ap, 6, 6)

        if self._pick_anchor_mode:
            painter.fillRect(QRectF(ir.left(), ir.top(), ir.width(), 28), QColor(245, 158, 11, 220))
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(ir.left(), ir.top(), ir.width(), 28),
                Qt.AlignCenter,
                "📍 CLICK VÀO TÂM NHÃN ĐỊNH VỊ MẪU TRÊN ẢNH ĐỂ LƯU OFFSET (ΔX, ΔY)"
            )

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pt = QPointF(event.pos())
        norm = self._widget_to_norm(pt)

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

        if 0 <= self.selected_idx < len(self.zones):
            z = self.zones[self.selected_idx]
            if z.get('follow_label_enabled') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                ax, ay = self._get_zone_anchor_ref(z)
                ap = self._norm_to_widget(ax, ay)
                if math.hypot(pt.x() - ap.x(), pt.y() - ap.y()) <= 12:
                    self._mode = 'DRAGGING_ANCHOR'
                    return
            for hname, hp in self._get_handles(z['rect']).items():
                if abs(pt.x() - hp.x()) <= self.HANDLE_SIZE and abs(pt.y() - hp.y()) <= self.HANDLE_SIZE:
                    self._mode = 'RESIZING'
                    self._active_handle = hname
                    self._drag_start = norm
                    self._orig_rect = list(z['rect'])
                    return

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

        self._mode = 'DRAWING'
        self._draw_start_norm = norm
        new_z = {
            'id': uuid.uuid4().hex[:6],
            'name': f"Seg ROI {len(self.zones) + 1}",
            'rule_enabled': True,
            'zone_type': 'INSPECTION',
            'exclusion_scope': 'INSIDE',
            'target_label': 'ALL',
            'position_mode': 'MASK_ANY',
            'min_overlap_pct': 10.0,
            'target_role': 'OK_LABEL',
            'count_operator': '<',
            'target_count': 1,
            'rect': [round(norm.x(), 4), round(norm.y(), 4), round(norm.x(), 4), round(norm.y(), 4)],
            'follow_label_enabled': False,
            'anchor_label': '',
            'follow_mode': 'OFFSET',
            'offset_dx': 0.0,
            'offset_dy': 0.0,
            'anchor_ref_pos': [round(norm.x(), 4), round(norm.y(), 4)],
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
            dx, dy = norm.x() - self._drag_start.x(), norm.y() - self._drag_start.y()
            x1, y1, x2, y2 = self._orig_rect
            wr, hr = x2 - x1, y2 - y1
            nx1 = max(0.0, min(1.0 - wr, x1 + dx))
            ny1 = max(0.0, min(1.0 - hr, y1 + dy))
            z['rect'] = [round(nx1, 4), round(ny1, 4), round(nx1 + wr, 4), round(ny1 + hr, 4)]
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


class SegTaskEditorDialog(QtWidgets.QDialog):
    """Cửa sổ All-in-One cho Card 5 — Segmentation Inspector Studio (SEG_INSPECTION)."""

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
        self.rule_data = default_seg_rule_data()
        if isinstance(rule_data, dict):
            self.rule_data.update(rule_data)
        self.available_labels = list(available_labels or [])
        self.cursor = cursor
        self.connection = connection
        self._updating_roi_form = False

        self.area_rules: List[Dict[str, Any]] = list(self.rule_data.get('area_rules') or [])
        self.relation_rules: List[Dict[str, Any]] = list(self.rule_data.get('relation_rules') or [])

        self.setWindowTitle(f"🎨 Segmentation Inspector Studio — Camera {self.camera_id} | Model {self.model_id}")
        self.setFont(QFont("Segoe UI", 10))
        self.resize(1500, 900)
        self.setMinimumSize(1180, 720)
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
            QTabBar::tab:selected { background: #86198f; color: #ffffff; }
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

        # Header Bar
        top_bar = QtWidgets.QFrame()
        top_bar.setStyleSheet("background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px;")
        top_lay = QtWidgets.QHBoxLayout(top_bar)
        top_lay.setSpacing(12)

        top_lay.addWidget(QtWidgets.QLabel("<b>Tên Task Segmentation:</b>"))
        self.txt_task_name = QtWidgets.QLineEdit()
        self.txt_task_name.setMinimumWidth(260)
        top_lay.addWidget(self.txt_task_name)

        self.chk_enabled = QtWidgets.QCheckBox("Kích hoạt [✓]")
        self.chk_enabled.setChecked(True)
        self.chk_enabled.setStyleSheet("font-weight: 600; color: #15803d;")
        top_lay.addWidget(self.chk_enabled)
        top_lay.addStretch()
        root.addWidget(top_bar)

        # Body Split
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)

        # --- LEFT: INTERACTIVE MASK CANVAS ---
        left_box = QtWidgets.QGroupBox("🖼️ Khung Nhìn Ảnh Mẫu & Preview Mask / Vùng ROI")
        left_lay = QtWidgets.QVBoxLayout(left_box)
        left_lay.setSpacing(8)

        tb = QtWidgets.QHBoxLayout()
        self.btn_load_img = QtWidgets.QPushButton("📂 Tải Ảnh Mẫu")
        self.btn_load_img.clicked.connect(self._on_load_sample_image)
        tb.addWidget(self.btn_load_img)

        self.btn_preview_seg = QtWidgets.QPushButton("🤖 Detect Thử Seg")
        self.btn_preview_seg.setStyleSheet("background:#fae8ff; color:#86198f; border:1px solid #e879f9; border-radius:4px; padding:5px 10px; font-weight:600;")
        self.btn_preview_seg.clicked.connect(self._on_preview_detect_seg)
        tb.addWidget(self.btn_preview_seg)

        self.btn_add_roi = QtWidgets.QPushButton("➕ Thêm Vùng ROI")
        self.btn_add_roi.setStyleSheet("background:#ecfdf5; color:#047857; border:1px solid #6ee7b7; border-radius:4px; padding:5px 10px; font-weight:600;")
        self.btn_add_roi.clicked.connect(lambda: self.canvas.add_new_zone('INSPECTION', self.available_labels[0] if self.available_labels else ''))
        tb.addWidget(self.btn_add_roi)

        self.btn_del_roi = QtWidgets.QPushButton("🗑️ Xóa Vùng")
        self.btn_del_roi.setStyleSheet("background:#fee2e2; color:#b91c1c; border:1px solid #fca5a5; border-radius:4px; padding:5px 10px; font-weight:600;")
        tb.addWidget(self.btn_del_roi)
        tb.addStretch()
        left_lay.addLayout(tb)

        self.canvas = SegZoneCanvasWidget(self)
        self.btn_del_roi.clicked.connect(self.canvas.delete_selected_zone)
        self.canvas.zoneSelected.connect(self._on_roi_selected)
        self.canvas.zonesChanged.connect(self._on_roi_zones_changed)
        self.canvas.anchorRefPicked.connect(self._on_anchor_ref_picked)
        left_lay.addWidget(self.canvas, 1)

        self.lbl_canvas_info = QtWidgets.QLabel("💡 Mẹo: Tải ảnh mẫu rồi bấm '🤖 Detect Thử Seg' để xem diện tích thực (px²) từng vùng Mask.")
        self.lbl_canvas_info.setStyleSheet("color: #475569; font-size: 9.5pt;")
        self.lbl_canvas_info.setWordWrap(True)
        left_lay.addWidget(self.lbl_canvas_info)
        body.addWidget(left_box, 5)

        # --- RIGHT: 4-TAB SEGMENTATION STUDIO ---
        self.tabs = QtWidgets.QTabWidget()
        tab_bar = _AutoFitTabBar(self.tabs)
        tab_bar.setExpanding(False)
        tab_bar.setElideMode(Qt.ElideNone)
        tab_bar.setUsesScrollButtons(True)
        self.tabs.setTabBar(tab_bar)
        self.tabs.addTab(self._build_tab_area(), "📏 1. Diện Tích Mask")
        self.tabs.addTab(self._build_tab_relations(), "📊 2. So Sánh & Che Phủ")
        self.tabs.addTab(self._build_tab_roi(), "🖼️ 3. ROI Mask")
        self.tabs.addTab(self._build_tab_overlay_plc(), "🎨 4. Overlay & PLC")
        body.addWidget(self.tabs, 6)

        root.addLayout(body, 1)

        # Footer
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch()
        btn_cancel = QtWidgets.QPushButton("Hủy Bỏ")
        btn_cancel.setFixedSize(110, 36)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)

        btn_save = QtWidgets.QPushButton("💾 Lưu Cấu Hình Seg")
        btn_save.setFixedSize(175, 36)
        btn_save.setStyleSheet("background:#86198f; color:#ffffff; border:none; border-radius:6px; font-weight:bold;")
        btn_save.clicked.connect(self._on_save)
        foot.addWidget(btn_save)
        root.addLayout(foot)

    # ------------------------------------------------------------------
    # TAB 1: DIỆN TÍCH & HÌNH DẠNG MASK
    # ------------------------------------------------------------------
    def _build_tab_area(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        self.tbl_areas = QtWidgets.QTableWidget(0, 6)
        self.tbl_areas.setHorizontalHeaderLabels(["Tên Luật", "Nhãn Áp Dụng", "Thông Số", "Toán Tử", "Ngưỡng", "Khi Thỏa"])
        ar_hdr = self.tbl_areas.horizontalHeader()
        ar_hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for _c in range(1, 6):
            ar_hdr.setSectionResizeMode(_c, QtWidgets.QHeaderView.ResizeToContents)
        ar_hdr.setMinimumSectionSize(70)
        self.tbl_areas.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_areas.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl_areas.verticalHeader().setVisible(False)
        self.tbl_areas.itemSelectionChanged.connect(self._on_area_row_selected)
        lay.addWidget(self.tbl_areas, 1)

        grp = QtWidgets.QGroupBox("📏 Thiết Lập Luật Diện Tích / Chu Vi / Hình Dạng Mask")
        f = QtWidgets.QFormLayout(grp)

        self.txt_ar_name = QtWidgets.QLineEdit()
        self.txt_ar_name.setPlaceholderText("VD: Tong_Dien_Tich_Bui_Chi")
        f.addRow("Tên Luật:", self.txt_ar_name)

        self.combo_ar_label = QtWidgets.QComboBox()
        self.combo_ar_label.setEditable(True)
        self.combo_ar_label.addItem("ALL")
        for lbl in self.available_labels:
            self.combo_ar_label.addItem(lbl)
        f.addRow("Nhãn Áp Dụng:", self.combo_ar_label)

        self.combo_ar_metric = QtWidgets.QComboBox()
        for code, txt in [
            ("SINGLE_AREA", "Diện tích từng Mask S(A) (px²)"),
            ("TOTAL_AREA", "Tổng diện tích tất cả Mask Σ S(A) (px²)"),
            ("MAX_AREA", "Diện tích vết lớn nhất Max S(A) (px²)"),
            ("MIN_AREA", "Diện tích vết nhỏ nhất Min S(A) (px²)"),
            ("SINGLE_PERIMETER", "Chu vi từng Mask P(A) (px)"),
            ("TOTAL_PERIMETER", "Tổng chu vi Σ P(A) (px)"),
            ("FILL_RATIO", "Độ đặc / Lấp đầy S/(W×H) (%)"),
            ("CIRCULARITY", "Độ tròn 4πS/P² (0..1)"),
        ]:
            self.combo_ar_metric.addItem(txt, code)
        f.addRow("Thông Số Đo:", self.combo_ar_metric)

        self.combo_ar_op = QtWidgets.QComboBox()
        for op_s in (">", ">=", "<", "<=", "==", "!=", "BETWEEN"):
            self.combo_ar_op.addItem(op_s, op_s)
        f.addRow("Toán Tử:", self.combo_ar_op)

        vals = QtWidgets.QHBoxLayout()
        self.spin_ar_thresh = QtWidgets.QDoubleSpinBox()
        self.spin_ar_thresh.setRange(0.0, 100000000.0)
        self.spin_ar_thresh.setDecimals(2)
        self.spin_ar_thresh.setValue(1000.0)
        self.spin_ar_min = QtWidgets.QDoubleSpinBox()
        self.spin_ar_min.setRange(0.0, 100000000.0)
        self.spin_ar_min.setDecimals(2)
        self.spin_ar_max = QtWidgets.QDoubleSpinBox()
        self.spin_ar_max.setRange(0.0, 100000000.0)
        self.spin_ar_max.setDecimals(2)
        self.spin_ar_max.setValue(5000.0)
        vals.addWidget(QtWidgets.QLabel("Ngưỡng:"))
        vals.addWidget(self.spin_ar_thresh)
        vals.addWidget(QtWidgets.QLabel("Min:"))
        vals.addWidget(self.spin_ar_min)
        vals.addWidget(QtWidgets.QLabel("Max:"))
        vals.addWidget(self.spin_ar_max)
        f.addRow("Giá Trị:", vals)

        self.combo_ar_res = QtWidgets.QComboBox()
        self.combo_ar_res.addItem("🔴 Thỏa điều kiện ⇒ NG", "NG")
        self.combo_ar_res.addItem("🟢 Thỏa điều kiện ⇒ OK (Ngược lại ⇒ NG)", "OK")
        f.addRow("Phán Định:", self.combo_ar_res)

        brow = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton("➕ Thêm Luật")
        b1.clicked.connect(self._on_add_area_rule)
        b2 = QtWidgets.QPushButton("💾 Cập Nhật Dòng Chọn")
        b2.clicked.connect(self._on_update_area_rule)
        b3 = QtWidgets.QPushButton("🗑️ Xóa Luật")
        b3.clicked.connect(self._on_del_area_rule)
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addWidget(b3)
        f.addRow(brow)

        lay.addWidget(grp)
        return w

    def _refresh_area_table(self):
        self.tbl_areas.setRowCount(len(self.area_rules))
        for r, item in enumerate(self.area_rules):
            self.tbl_areas.setItem(r, 0, QtWidgets.QTableWidgetItem(str(item.get('name', ''))))
            self.tbl_areas.setItem(r, 1, QtWidgets.QTableWidgetItem(str(item.get('target_label', 'ALL'))))
            self.tbl_areas.setItem(r, 2, QtWidgets.QTableWidgetItem(str(item.get('metric', 'SINGLE_AREA'))))
            op = str(item.get('operator', '>'))
            self.tbl_areas.setItem(r, 3, QtWidgets.QTableWidgetItem(op))
            thr = f"{item.get('min_value', 0):g}..{item.get('max_value', 0):g}" if op == 'BETWEEN' else f"{item.get('threshold', 0):g}"
            self.tbl_areas.setItem(r, 4, QtWidgets.QTableWidgetItem(thr))
            self.tbl_areas.setItem(r, 5, QtWidgets.QTableWidgetItem(str(item.get('condition_true_result', 'NG'))))

    def _collect_area_form(self) -> Dict[str, Any]:
        return {
            'id': uuid.uuid4().hex[:6],
            'name': self.txt_ar_name.text().strip() or f"Area {self.combo_ar_label.currentText().strip()}",
            'enabled': True,
            'target_label': self.combo_ar_label.currentText().strip() or 'ALL',
            'metric': self.combo_ar_metric.currentData() or 'SINGLE_AREA',
            'operator': self.combo_ar_op.currentData() or '>',
            'threshold': float(self.spin_ar_thresh.value()),
            'min_value': float(self.spin_ar_min.value()),
            'max_value': float(self.spin_ar_max.value()),
            'condition_true_result': self.combo_ar_res.currentData() or 'NG',
        }

    def _on_add_area_rule(self):
        self.area_rules.append(self._collect_area_form())
        self._refresh_area_table()

    def _on_update_area_rule(self):
        row = self.tbl_areas.currentRow()
        if 0 <= row < len(self.area_rules):
            old_id = self.area_rules[row].get('id', uuid.uuid4().hex[:6])
            upd = self._collect_area_form()
            upd['id'] = old_id
            self.area_rules[row] = upd
            self._refresh_area_table()

    def _on_del_area_rule(self):
        row = self.tbl_areas.currentRow()
        if 0 <= row < len(self.area_rules):
            self.area_rules.pop(row)
            self._refresh_area_table()

    def _on_area_row_selected(self):
        row = self.tbl_areas.currentRow()
        if 0 <= row < len(self.area_rules):
            ar = self.area_rules[row]
            self.txt_ar_name.setText(str(ar.get('name', '')))
            self.combo_ar_label.setCurrentText(str(ar.get('target_label', 'ALL')))
            im = self.combo_ar_metric.findData(ar.get('metric', 'SINGLE_AREA'))
            if im >= 0:
                self.combo_ar_metric.setCurrentIndex(im)
            io = self.combo_ar_op.findData(ar.get('operator', '>'))
            if io >= 0:
                self.combo_ar_op.setCurrentIndex(io)
            self.spin_ar_thresh.setValue(float(ar.get('threshold', 1000.0)))
            self.spin_ar_min.setValue(float(ar.get('min_value', 0.0)))
            self.spin_ar_max.setValue(float(ar.get('max_value', 5000.0)))
            ir = self.combo_ar_res.findData(ar.get('condition_true_result', 'NG'))
            if ir >= 0:
                self.combo_ar_res.setCurrentIndex(ir)

    # ------------------------------------------------------------------
    # TAB 2: TOÁN TỬ SO SÁNH DIỆN TÍCH S(A) vs S(B)/k & TỶ LỆ CHE PHỦ
    # ------------------------------------------------------------------
    def _build_tab_relations(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.tbl_rels = QtWidgets.QTableWidget(0, 6)
        self.tbl_rels.setHorizontalHeaderLabels(["Tên Luật", "Kiểu Toán Tử", "Nhãn A", "Toán Tử", "Nhãn B / Ngưỡng", "Kết Quả"])
        rel_hdr = self.tbl_rels.horizontalHeader()
        rel_hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for _c in range(1, 6):
            rel_hdr.setSectionResizeMode(_c, QtWidgets.QHeaderView.ResizeToContents)
        rel_hdr.setMinimumSectionSize(70)
        self.tbl_rels.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tbl_rels.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tbl_rels.verticalHeader().setVisible(False)
        self.tbl_rels.setFixedHeight(130)
        self.tbl_rels.itemSelectionChanged.connect(self._on_rel_row_selected)
        lay.addWidget(self.tbl_rels)

        grp = QtWidgets.QGroupBox("📊 Thiết Lập Toán Tử So Sánh Diện Tích & Che Phủ Mask (A vs B)")
        f = QtWidgets.QFormLayout(grp)

        self.txt_rel_name = QtWidgets.QLineEdit()
        self.txt_rel_name.setPlaceholderText("VD: A_che_phu_qua_50pct_B")
        f.addRow("Tên Luật:", self.txt_rel_name)

        self.combo_rel_mode = QtWidgets.QComboBox()
        for code, txt in [
            ("AREA_COMPARE", "📏 So sánh S(A) với S(B) [*, /, +, -] k  (VD: S(A) >= S(B) / 2 => NG)"),
            ("COVERAGE_A_ON_B", "🟠 A che phủ lên B: S(A ∩ B) / S(B) × 100%  (VD: >= 50% (1/2) => NG)"),
            ("CONTAINMENT_A_IN_B", "🟢 Phần A nằm trong B: S(A ∩ B) / S(A) × 100%  (VD: < 80% => NG)"),
            ("SPILLOVER_PCT", "🔴 Tỷ lệ A tràn ra ngoài B: S(A \\ B) / S(A) × 100%"),
            ("SPILLOVER_PX", "🔴 Diện tích A tràn ra ngoài B: S(A \\ B) (px²)"),
            ("OVERLAP_AREA_PX", "🟡 Diện tích giao S(A ∩ B) so với Hằng số hoặc S(B)/k (px²)"),
            ("AREA_RATIO_PCT", "📊 Tỷ lệ diện tích tổng: S(A) / S(B) × 100%"),
            ("MASK_IOU_PCT", "🎯 Độ trùng khớp Mask IoU: S(A ∩ B) / S(A ∪ B) × 100%"),
        ]:
            self.combo_rel_mode.addItem(txt, code)
        self.combo_rel_mode.currentIndexChanged.connect(self._update_rel_preview)
        f.addRow("Loại Bài Toán:", self.combo_rel_mode)

        ra = QtWidgets.QHBoxLayout()
        self.combo_rel_la = QtWidgets.QComboBox()
        self.combo_rel_la.setEditable(True)
        for lbl in self.available_labels:
            self.combo_rel_la.addItem(lbl)
        self.combo_rel_la.currentTextChanged.connect(self._update_rel_preview)
        self.combo_rel_sa = QtWidgets.QComboBox()
        for sc, st in [("SUM_ALL", "Gộp tất cả Mask A"), ("LARGEST_AREA", "Mask A lớn nhất"), ("BEST_CONF", "Mask A Conf cao nhất"), ("SMALLEST_AREA", "Mask A nhỏ nhất")]:
            self.combo_rel_sa.addItem(st, sc)
        ra.addWidget(self.combo_rel_la, 1)
        ra.addWidget(self.combo_rel_sa, 1)
        f.addRow("Nhãn A:", ra)

        rb = QtWidgets.QHBoxLayout()
        self.combo_rel_lb = QtWidgets.QComboBox()
        self.combo_rel_lb.setEditable(True)
        for lbl in self.available_labels:
            self.combo_rel_lb.addItem(lbl)
        self.combo_rel_lb.currentTextChanged.connect(self._update_rel_preview)
        self.combo_rel_sb = QtWidgets.QComboBox()
        for sc, st in [("SUM_ALL", "Gộp tất cả Mask B"), ("LARGEST_AREA", "Mask B lớn nhất"), ("BEST_CONF", "Mask B Conf cao nhất"), ("SMALLEST_AREA", "Mask B nhỏ nhất")]:
            self.combo_rel_sb.addItem(st, sc)
        rb.addWidget(self.combo_rel_lb, 1)
        rb.addWidget(self.combo_rel_sb, 1)
        f.addRow("Nhãn B:", rb)

        op_row = QtWidgets.QHBoxLayout()
        self.combo_rel_op = QtWidgets.QComboBox()
        for op_s in (">", ">=", "<", "<=", "==", "!=", "BETWEEN"):
            self.combo_rel_op.addItem(op_s, op_s)
        self.combo_rel_op.setCurrentIndex(1)  # >=
        self.combo_rel_op.currentIndexChanged.connect(self._update_rel_preview)

        self.combo_rel_mathop = QtWidgets.QComboBox()
        for mo, mt in [("NONE", "Không (1×)"), ("/", "Chia (÷ k)"), ("*", "Nhân (× k)"), ("+", "Cộng (+ k)"), ("-", "Trừ (- k)")]:
            self.combo_rel_mathop.addItem(mt, mo)
        self.combo_rel_mathop.setCurrentIndex(1)  # /
        self.combo_rel_mathop.currentIndexChanged.connect(self._update_rel_preview)

        self.spin_rel_mathval = QtWidgets.QDoubleSpinBox()
        self.spin_rel_mathval.setRange(-1000000.0, 1000000.0)
        self.spin_rel_mathval.setDecimals(3)
        self.spin_rel_mathval.setValue(2.0)
        self.spin_rel_mathval.valueChanged.connect(self._update_rel_preview)

        op_row.addWidget(QtWidgets.QLabel("So sánh:"))
        op_row.addWidget(self.combo_rel_op)
        op_row.addWidget(QtWidgets.QLabel("Phép tính S(B):"))
        op_row.addWidget(self.combo_rel_mathop)
        op_row.addWidget(QtWidgets.QLabel("k ="))
        op_row.addWidget(self.spin_rel_mathval)
        f.addRow("Toán Tử & Hệ Số:", op_row)

        vrow = QtWidgets.QHBoxLayout()
        self.spin_rel_thresh = QtWidgets.QDoubleSpinBox()
        self.spin_rel_thresh.setRange(0.0, 100000000.0)
        self.spin_rel_thresh.setDecimals(2)
        self.spin_rel_thresh.setValue(50.0)
        self.spin_rel_thresh.valueChanged.connect(self._update_rel_preview)

        self.spin_rel_min = QtWidgets.QDoubleSpinBox()
        self.spin_rel_min.setRange(0.0, 100000000.0)
        self.spin_rel_min.setDecimals(2)
        self.spin_rel_min.valueChanged.connect(self._update_rel_preview)

        self.spin_rel_max = QtWidgets.QDoubleSpinBox()
        self.spin_rel_max.setRange(0.0, 100000000.0)
        self.spin_rel_max.setDecimals(2)
        self.spin_rel_max.setValue(50.0)
        self.spin_rel_max.valueChanged.connect(self._update_rel_preview)

        vrow.addWidget(QtWidgets.QLabel("Ngưỡng (%/px²):"))
        vrow.addWidget(self.spin_rel_thresh)
        vrow.addWidget(QtWidgets.QLabel("Min:"))
        vrow.addWidget(self.spin_rel_min)
        vrow.addWidget(QtWidgets.QLabel("Max:"))
        vrow.addWidget(self.spin_rel_max)
        f.addRow("Ngưỡng So Sánh:", vrow)

        self.combo_rel_res = QtWidgets.QComboBox()
        self.combo_rel_res.addItem("🔴 Thỏa điều kiện ⇒ NG", "NG")
        self.combo_rel_res.addItem("🟢 Thỏa điều kiện ⇒ OK (Không thỏa ⇒ NG)", "OK")
        self.combo_rel_res.currentIndexChanged.connect(self._update_rel_preview)
        f.addRow("Phán Định:", self.combo_rel_res)

        self.lbl_rel_preview = QtWidgets.QLabel()
        self.lbl_rel_preview.setWordWrap(True)
        self.lbl_rel_preview.setStyleSheet("background:#fdf4ff; border-left:3px solid #a21caf; padding:6px 8px; color:#581c87; font-weight:600;")
        f.addRow("Công Thức:", self.lbl_rel_preview)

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
        lay.addStretch()
        scroll.setWidget(w)
        self._update_rel_preview()
        return scroll

    def _update_rel_preview(self, *_args):
        mode = self.combo_rel_mode.currentData() or 'AREA_COMPARE'
        la = self.combo_rel_la.currentText().strip() or 'A'
        lb = self.combo_rel_lb.currentText().strip() or 'B'
        op = self.combo_rel_op.currentData() or '>='
        mo = self.combo_rel_mathop.currentData() or 'NONE'
        mv = self.spin_rel_mathval.value()
        thr = self.spin_rel_thresh.value()
        mn, mx = self.spin_rel_min.value(), self.spin_rel_max.value()
        res = self.combo_rel_res.currentData() or 'NG'

        uses_math = mode in ('AREA_COMPARE', 'OVERLAP_AREA_PX')
        self.combo_rel_mathop.setEnabled(uses_math)
        self.spin_rel_mathval.setEnabled(uses_math and mo != 'NONE')
        uses_thresh = (mode != 'AREA_COMPARE') and not (mode == 'OVERLAP_AREA_PX' and mo != 'NONE')
        self.spin_rel_thresh.setEnabled(uses_thresh and op != 'BETWEEN')
        self.spin_rel_min.setEnabled(op == 'BETWEEN')
        self.spin_rel_max.setEnabled(op == 'BETWEEN')

        rhs_rng = f"[{mn:g} .. {mx:g}]"
        math_s = f" {mo} {mv:g}" if mo != 'NONE' else ""
        if mode == 'AREA_COMPARE':
            expr = f"S({la}) {op} (S({lb}){math_s})"
        elif mode == 'COVERAGE_A_ON_B':
            expr = f"Tỷ lệ '{la}' che phủ '{lb}' = S({la}∩{lb})/S({lb})×100% {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g}%'}"
        elif mode == 'CONTAINMENT_A_IN_B':
            expr = f"Phần '{la}' nằm trong '{lb}' = S({la}∩{lb})/S({la})×100% {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g}%'}"
        elif mode == 'SPILLOVER_PCT':
            expr = f"Tỷ lệ '{la}' tràn ngoài '{lb}' = S({la}\\{lb})/S({la})×100% {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g}%'}"
        elif mode == 'SPILLOVER_PX':
            expr = f"Diện tích '{la}' tràn ngoài '{lb}' = S({la}\\{lb}) {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g} px²'}"
        elif mode == 'OVERLAP_AREA_PX':
            rhs_ov = f"(S({lb}){math_s})" if mo != 'NONE' else (rhs_rng if op == 'BETWEEN' else f"{thr:g} px²")
            expr = f"Diện tích giao S({la}∩{lb}) {op} {rhs_ov}"
        elif mode == 'AREA_RATIO_PCT':
            expr = f"Tỷ lệ diện tích S({la})/S({lb})×100% {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g}%'}"
        else:
            expr = f"Mask IoU({la}, {lb}) {op} {rhs_rng if op == 'BETWEEN' else f'{thr:g}%'}"

        self.lbl_rel_preview.setText(f"👉 Nếu {expr}  ⇒  {res}")

    def _refresh_rel_table(self):
        self.tbl_rels.setRowCount(len(self.relation_rules))
        for r, item in enumerate(self.relation_rules):
            self.tbl_rels.setItem(r, 0, QtWidgets.QTableWidgetItem(str(item.get('name', ''))))
            mode = str(item.get('relation_mode', 'AREA_COMPARE'))
            self.tbl_rels.setItem(r, 1, QtWidgets.QTableWidgetItem(mode))
            self.tbl_rels.setItem(r, 2, QtWidgets.QTableWidgetItem(str(item.get('label_a', ''))))
            op = str(item.get('operator', '>='))
            self.tbl_rels.setItem(r, 3, QtWidgets.QTableWidgetItem(op))
            lb = str(item.get('label_b', ''))
            mo = str(item.get('math_op', 'NONE'))
            mv = item.get('math_val', 1.0)
            if mode == 'AREA_COMPARE':
                rhs = f"S({lb}) {mo} {mv:g}" if mo != 'NONE' else f"S({lb})"
            elif op == 'BETWEEN':
                rhs = f"{lb} | {item.get('min_value', 0):g}..{item.get('max_value', 0):g}"
            else:
                rhs = f"{lb} | {item.get('threshold', 0):g}"
            self.tbl_rels.setItem(r, 4, QtWidgets.QTableWidgetItem(rhs))
            self.tbl_rels.setItem(r, 5, QtWidgets.QTableWidgetItem(str(item.get('condition_true_result', 'NG'))))

    def _collect_rel_form(self) -> Dict[str, Any]:
        return {
            'id': uuid.uuid4().hex[:6],
            'name': self.txt_rel_name.text().strip() or f"Seg Rule {len(self.relation_rules) + 1}",
            'enabled': True,
            'relation_mode': self.combo_rel_mode.currentData() or 'AREA_COMPARE',
            'label_a': self.combo_rel_la.currentText().strip(),
            'scope_a': self.combo_rel_sa.currentData() or 'SUM_ALL',
            'label_b': self.combo_rel_lb.currentText().strip(),
            'scope_b': self.combo_rel_sb.currentData() or 'SUM_ALL',
            'operator': self.combo_rel_op.currentData() or '>=',
            'math_op': self.combo_rel_mathop.currentData() or 'NONE',
            'math_val': float(self.spin_rel_mathval.value()),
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
            im = self.combo_rel_mode.findData(rr.get('relation_mode', 'AREA_COMPARE'))
            if im >= 0:
                self.combo_rel_mode.setCurrentIndex(im)
            self.combo_rel_la.setCurrentText(str(rr.get('label_a', '')))
            isa = self.combo_rel_sa.findData(rr.get('scope_a', 'SUM_ALL'))
            if isa >= 0:
                self.combo_rel_sa.setCurrentIndex(isa)
            self.combo_rel_lb.setCurrentText(str(rr.get('label_b', '')))
            isb = self.combo_rel_sb.findData(rr.get('scope_b', 'SUM_ALL'))
            if isb >= 0:
                self.combo_rel_sb.setCurrentIndex(isb)
            io = self.combo_rel_op.findData(rr.get('operator', '>='))
            if io >= 0:
                self.combo_rel_op.setCurrentIndex(io)
            imo = self.combo_rel_mathop.findData(rr.get('math_op', 'NONE'))
            if imo >= 0:
                self.combo_rel_mathop.setCurrentIndex(imo)
            self.spin_rel_mathval.setValue(float(rr.get('math_val', 2.0)))
            self.spin_rel_thresh.setValue(float(rr.get('threshold', 50.0)))
            self.spin_rel_min.setValue(float(rr.get('min_value', 0.0)))
            self.spin_rel_max.setValue(float(rr.get('max_value', 50.0)))
            ir = self.combo_rel_res.findData(rr.get('condition_true_result', 'NG'))
            if ir >= 0:
                self.combo_rel_res.setCurrentIndex(ir)
            self._update_rel_preview()

    # ------------------------------------------------------------------
    # TAB 3: VÙNG ROI MASK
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
        self.tbl_roi.setHorizontalHeaderLabels(["Tên Vùng", "Loại Vùng", "Nhãn", "Bám Nhãn"])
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

        nlay = QtWidgets.QHBoxLayout()
        nlay.addWidget(QtWidgets.QLabel("Tên Vùng:"))
        self.txt_roi_name = QtWidgets.QLineEdit()
        self.txt_roi_name.textChanged.connect(self._on_roi_field_changed)
        nlay.addWidget(self.txt_roi_name)
        lay.addLayout(nlay)

        self.grp_roi_rule = QtWidgets.QGroupBox("⚙️ Điều Kiện Kiểm Tra ROI Mask (Bỏ tích nếu chỉ Highlight)")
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

        pos_row = QtWidgets.QHBoxLayout()
        self.combo_roi_pos = QtWidgets.QComboBox()
        self.combo_roi_pos.addItem("🎨 Bất kỳ phần Mask nào chạm ROI", "MASK_ANY")
        self.combo_roi_pos.addItem("📊 Tỷ lệ Mask nằm trong ROI ≥ (%)", "MASK_PCT")
        self.combo_roi_pos.addItem("⬜ Toàn bộ Mask nằm trọn trong ROI", "MASK_ALL")
        self.combo_roi_pos.addItem("🎯 Tâm khối Mask (cx, cy) trong ROI", "CENTER")
        self.combo_roi_pos.currentIndexChanged.connect(self._on_roi_field_changed)
        self.spin_roi_ov_pct = QtWidgets.QDoubleSpinBox()
        self.spin_roi_ov_pct.setRange(1.0, 100.0)
        self.spin_roi_ov_pct.setValue(10.0)
        self.spin_roi_ov_pct.setSuffix("%")
        self.spin_roi_ov_pct.valueChanged.connect(self._on_roi_field_changed)
        pos_row.addWidget(self.combo_roi_pos, 2)
        pos_row.addWidget(self.spin_roi_ov_pct, 1)
        fr.addRow("Kiểu Khớp Mask:", pos_row)

        self.combo_roi_ex_scope = QtWidgets.QComboBox()
        self.combo_roi_ex_scope.addItem("🔴 Bỏ qua Mask BÊN TRONG ROI", "INSIDE")
        self.combo_roi_ex_scope.addItem("🟣 Bỏ qua Mask BÊN NGOÀI ROI", "OUTSIDE")
        self.combo_roi_ex_scope.currentIndexChanged.connect(self._on_roi_field_changed)
        fr.addRow("Phạm Vi Mask:", self.combo_roi_ex_scope)

        prow = QtWidgets.QHBoxLayout()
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
        prow.addWidget(self.combo_roi_role)
        prow.addWidget(self.combo_roi_op)
        prow.addWidget(self.spin_roi_cnt)
        fr.addRow("PRESENCE (NG khi):", prow)
        lay.addWidget(self.grp_roi_rule)

        self.grp_roi_follow = QtWidgets.QGroupBox("🎯 Mask ROI Follow Label")
        ff = QtWidgets.QFormLayout(self.grp_roi_follow)

        self.chk_roi_follow = QtWidgets.QCheckBox("🎯 Bật bám theo nhãn định vị")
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
        self.combo_roi_fmode.addItem("Khớp khung BBox nhãn", "BBOX")
        self.combo_roi_fmode.currentIndexChanged.connect(self._on_roi_field_changed)
        ff.addRow("Kiểu Khớp:", self.combo_roi_fmode)

        orow = QtWidgets.QHBoxLayout()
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
        orow.addWidget(self.spin_roi_dx)
        orow.addWidget(self.spin_roi_dy)
        ff.addRow("Offset:", orow)

        pbrow = QtWidgets.QHBoxLayout()
        self.btn_pick_anc = QtWidgets.QPushButton("📍 Chấm Tâm Mẫu")
        self.btn_pick_anc.setCheckable(True)
        self.btn_pick_anc.toggled.connect(lambda c: self.canvas.set_pick_anchor_mode(c))
        self.btn_auto_anc = QtWidgets.QPushButton("🤖 Tự Detect Tâm Mẫu")
        self.btn_auto_anc.clicked.connect(self._on_auto_detect_anchor_seg)
        pbrow.addWidget(self.btn_pick_anc)
        pbrow.addWidget(self.btn_auto_anc)
        ff.addRow("Lấy Mốc Mẫu:", pbrow)

        lay.addWidget(self.grp_roi_follow)
        lay.addStretch()
        scroll.setWidget(w)
        return scroll

    # ------------------------------------------------------------------
    # TAB 4: OVERLAY MASK & TÍN HIỆU PLC
    # ------------------------------------------------------------------
    def _build_tab_overlay_plc(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        grp_ov = QtWidgets.QGroupBox("🎨 Tùy Chỉnh Hiển Thị Lớp Phủ Mask (Overlay)")
        fo = QtWidgets.QFormLayout(grp_ov)
        arow = QtWidgets.QHBoxLayout()
        self.slider_alpha = QtWidgets.QSlider(Qt.Horizontal)
        self.slider_alpha.setRange(0, 90)
        self.slider_alpha.setValue(35)
        self.lbl_alpha = QtWidgets.QLabel("35%")
        self.slider_alpha.valueChanged.connect(lambda v: self.lbl_alpha.setText(f"{v}%"))
        arow.addWidget(self.slider_alpha, 1)
        arow.addWidget(self.lbl_alpha)
        fo.addRow("Độ mờ phủ màu Mask:", arow)

        self.chk_draw_contour = QtWidgets.QCheckBox("Vẽ đường viền Contour xung quanh Mask")
        self.chk_draw_contour.setChecked(True)
        fo.addRow("Viền Contour:", self.chk_draw_contour)

        self.chk_draw_bbox = QtWidgets.QCheckBox("Vẽ thêm khung chữ nhật bao ngoài (AABB)")
        self.chk_draw_bbox.setChecked(False)
        fo.addRow("Khung Bao:", self.chk_draw_bbox)
        lay.addWidget(grp_ov)

        grp_plc = QtWidgets.QGroupBox("🔌 Cấu Hình Thanh Ghi PLC & Phán Định Chung Cho Task Segmentation")
        fp = QtWidgets.QFormLayout(grp_plc)
        self.txt_plc_reg = QtWidgets.QLineEdit()
        self.txt_plc_reg.setPlaceholderText("Để trống nếu không gửi thanh ghi riêng")
        fp.addRow("Thanh ghi PLC:", self.txt_plc_reg)

        self.spin_plc_state = QtWidgets.QSpinBox()
        self.spin_plc_state.setRange(-32768, 65535)
        self.spin_plc_state.setValue(1)
        fp.addRow("Value State:", self.spin_plc_state)

        self.spin_plc_ok = QtWidgets.QSpinBox()
        self.spin_plc_ok.setRange(-32768, 65535)
        self.spin_plc_ok.setValue(1)
        fp.addRow("Value OK:", self.spin_plc_ok)

        self.spin_plc_ng = QtWidgets.QSpinBox()
        self.spin_plc_ng.setRange(-32768, 65535)
        self.spin_plc_ng.setValue(0)
        fp.addRow("Value NG:", self.spin_plc_ng)

        self.combo_action_fail = QtWidgets.QComboBox()
        self.combo_action_fail.addItems(["NG", "WARNING", "IGNORE"])
        fp.addRow("Phán Định Khi Lỗi:", self.combo_action_fail)

        self.txt_desc = QtWidgets.QLineEdit()
        self.txt_desc.setPlaceholderText("Ghi chú cấu hình Segmentation...")
        fp.addRow("Mô tả:", self.txt_desc)
        lay.addWidget(grp_plc)
        lay.addStretch()
        return w

    # ------------------------------------------------------------------
    # ĐỒNG BỘ DỮ LIỆU & PREVIEW SEGMENTATION
    # ------------------------------------------------------------------
    def _load_data(self):
        self.txt_task_name.setText(str(self.task_data.get('task_name') or f"Seg_Inspector_Model_{self.model_id}"))
        self.chk_enabled.setChecked(bool(self.task_data.get('enabled', True)))

        self.slider_alpha.setValue(int(round(float(self.rule_data.get('overlay_alpha', 0.35)) * 100)))
        self.chk_draw_contour.setChecked(bool(self.rule_data.get('draw_contour', True)))
        self.chk_draw_bbox.setChecked(bool(self.rule_data.get('draw_bbox', False)))

        self.txt_plc_reg.setText(str(self.task_data.get('assign_register') or ''))
        self.spin_plc_state.setValue(int(self.task_data.get('value_state', self.task_data.get('Value_State', 1)) or 1))
        self.spin_plc_ok.setValue(int(self.task_data.get('value_bit_on', self.task_data.get('value_ok', 1)) or 1))
        self.spin_plc_ng.setValue(int(self.task_data.get('value_bit_off', self.task_data.get('value_ng', 0)) or 0))
        idx_act = self.combo_action_fail.findText(str(self.task_data.get('action_on_fail') or 'NG'))
        if idx_act >= 0:
            self.combo_action_fail.setCurrentIndex(idx_act)
        self.txt_desc.setText(str(self.rule_data.get('description') or ''))

        self._refresh_area_table()
        self._refresh_rel_table()
        self.canvas.set_zones(list(self.rule_data.get('roi_zones') or []))

    def _refresh_roi_table(self):
        zones = self.canvas.get_zones()
        self.tbl_roi.blockSignals(True)
        self.tbl_roi.setRowCount(len(zones))
        for r, z in enumerate(zones):
            self.tbl_roi.setItem(r, 0, QtWidgets.QTableWidgetItem(str(z.get('name', ''))))
            t_disp = "✨ HIGHLIGHT" if not bool(z.get('rule_enabled', True)) else str(z.get('zone_type', 'INSPECTION')).upper()
            self.tbl_roi.setItem(r, 1, QtWidgets.QTableWidgetItem(t_disp))
            self.tbl_roi.setItem(r, 2, QtWidgets.QTableWidgetItem(str(z.get('target_label', 'ALL'))))
            f_disp = f"🎯 {z.get('anchor_label', '')} ({z.get('follow_mode', 'OFFSET')})" if z.get('follow_label_enabled') else "— Cố định"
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
        i_p = self.combo_roi_pos.findData(str(z.get('position_mode', 'MASK_ANY')).upper())
        self.combo_roi_pos.setCurrentIndex(i_p if i_p >= 0 else 0)
        self.spin_roi_ov_pct.setValue(float(z.get('min_overlap_pct', 10.0) or 10.0))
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
        self.spin_roi_dx.setValue(float(z.get('offset_dx', 0.0) or 0.0))
        self.spin_roi_dy.setValue(float(z.get('offset_dy', 0.0) or 0.0))
        self._update_roi_control_states()
        self._updating_roi_form = False

    def _update_roi_control_states(self):
        zt = self.combo_roi_type.currentData() or 'INSPECTION'
        self.spin_roi_ov_pct.setEnabled((self.combo_roi_pos.currentData() or 'MASK_ANY') == 'MASK_PCT')
        self.combo_roi_ex_scope.setEnabled(zt == 'EXCLUSION')
        self.combo_roi_role.setEnabled(zt == 'PRESENCE')
        self.combo_roi_op.setEnabled(zt == 'PRESENCE')
        self.spin_roi_cnt.setEnabled(zt == 'PRESENCE')

        is_f = self.chk_roi_follow.isChecked()
        is_off = is_f and (self.combo_roi_fmode.currentData() or 'OFFSET') == 'OFFSET'
        self.combo_roi_anchor.setEnabled(is_f)
        self.combo_roi_fmode.setEnabled(is_f)
        self.spin_roi_dx.setEnabled(is_off)
        self.spin_roi_dy.setEnabled(is_off)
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
        z['name'] = self.txt_roi_name.text().strip() or f"Seg ROI {idx + 1}"
        z['rule_enabled'] = self.grp_roi_rule.isChecked()
        z['zone_type'] = self.combo_roi_type.currentData() or 'INSPECTION'
        z['target_label'] = self.combo_roi_label.currentText().strip() or 'ALL'
        z['position_mode'] = self.combo_roi_pos.currentData() or 'MASK_ANY'
        z['min_overlap_pct'] = float(self.spin_roi_ov_pct.value())
        z['exclusion_scope'] = self.combo_roi_ex_scope.currentData() or 'INSIDE'
        z['target_role'] = self.combo_roi_role.currentData() or 'OK_LABEL'
        z['count_operator'] = self.combo_roi_op.currentData() or '<'
        z['target_count'] = int(self.spin_roi_cnt.value())
        z['follow_label_enabled'] = self.chk_roi_follow.isChecked()
        z['anchor_label'] = self.combo_roi_anchor.currentText().strip()
        z['follow_mode'] = self.combo_roi_fmode.currentData() or 'OFFSET'
        z['offset_dx'] = round(float(self.spin_roi_dx.value()), 4)
        z['offset_dy'] = round(float(self.spin_roi_dy.value()), 4)
        rect = z['rect']
        z['anchor_ref_pos'] = [
            round(max(0.0, min(1.0, (rect[0] + rect[2]) / 2.0 - z['offset_dx'])), 4),
            round(max(0.0, min(1.0, (rect[1] + rect[3]) / 2.0 - z['offset_dy'])), 4),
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
            self, "Chọn Ảnh Mẫu Segmentation", "", "Hình Ảnh (*.png *.jpg *.jpeg *.bmp);;Tất cả (*.*)"
        )
        if path and not self.canvas.load_image_from_path(path):
            QtWidgets.QMessageBox.warning(self, "Lỗi", "Không thể đọc tệp ảnh đã chọn.")

    def _find_loaded_seg_model(self):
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
            _log.debug("_find_loaded_seg_model error: %s", e)
        return None

    def _run_seg_on_canvas_pixmap(self) -> List[Dict[str, Any]]:
        if self.canvas.pixmap is None or self.canvas.pixmap.isNull():
            return []
        yolo_model = self._find_loaded_seg_model()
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
        if results and getattr(results[0], 'boxes', None) is not None and len(results[0].boxes) > 0:
            r0 = results[0]
            boxes = r0.boxes
            masks = getattr(r0, 'masks', None)
            names = getattr(r0, 'names', None) or getattr(yolo_model, 'names', {})
            xyxy = boxes.xyxy.cpu().numpy()
            cls_all = boxes.cls.cpu().numpy()
            conf_all = boxes.conf.cpu().numpy()
            masks_xy = list(masks.xy) if (masks is not None and hasattr(masks, 'xy') and masks.xy is not None) else []
            for i in range(len(cls_all)):
                cid = int(cls_all[i])
                cname = str(names.get(cid, cid) if isinstance(names, dict) else names[cid])
                xmin, ymin, xmax, ymax = [float(v) for v in xyxy[i]]
                poly_raw = masks_xy[i] if i < len(masks_xy) else None
                m = compute_polygon_metrics(poly_raw, (xmin, ymin, xmax, ymax))
                out.append({
                    'label': cname, 'conf': float(conf_all[i]),
                    'cx': m['cx'], 'cy': m['cy'],
                    'mask_area': m['mask_area'], 'mask_perimeter': m['mask_perimeter'],
                    'mask_poly': poly_raw.tolist() if (poly_raw is not None and len(poly_raw) >= 3) else [],
                })
        return out

    def _on_preview_detect_seg(self):
        if self.canvas.pixmap is None or self.canvas.pixmap.isNull():
            QtWidgets.QMessageBox.information(self, "Chưa có ảnh mẫu", "Vui lòng nhấn '📂 Tải Ảnh Mẫu' trước.")
            return
        masks = self._run_seg_on_canvas_pixmap()
        self.canvas.set_preview_masks(masks)
        if not masks:
            QtWidgets.QMessageBox.information(
                self, "Kết quả Detect Thử Segmentation",
                "Không phát hiện đối tượng Mask nào (hoặc Model Segmentation chưa được nạp trên tab Model này)."
            )
            return
        summary = ", ".join(f"{m['label']} (S={int(m['mask_area'])}px²)" for m in masks[:6])
        self.lbl_canvas_info.setText(f"✅ Phát hiện {len(masks)} Mask: {summary}")

    def _on_auto_detect_anchor_seg(self):
        idx = self.canvas.selected_idx
        zones = self.canvas.get_zones()
        if not (0 <= idx < len(zones)):
            return
        masks = self._run_seg_on_canvas_pixmap()
        self.canvas.set_preview_masks(masks)
        anchor_lbl = self.combo_roi_anchor.currentText().strip().lower()
        matched = [m for m in masks if m['label'].lower() == anchor_lbl]
        if not matched:
            QtWidgets.QMessageBox.information(
                self, "Chưa tìm thấy nhãn Anchor",
                f"Không tìm thấy nhãn '{self.combo_roi_anchor.currentText().strip()}' trên ảnh mẫu."
            )
            return
        best = max(matched, key=lambda m: m['conf'])
        pw = max(1.0, float(self.canvas.pixmap.width()))
        ph = max(1.0, float(self.canvas.pixmap.height()))
        z = zones[idx]
        z['anchor_ref_pos'] = [round(best['cx'] / pw, 4), round(best['cy'] / ph, 4)]
        self.canvas._sync_zone_offset_from_rect(z)
        self._updating_roi_form = True
        self.spin_roi_dx.setValue(float(z.get('offset_dx', 0.0)))
        self.spin_roi_dy.setValue(float(z.get('offset_dy', 0.0)))
        self._updating_roi_form = False
        self.canvas.update()
        self._refresh_roi_table()

    def _on_save(self):
        task_name = self.txt_task_name.text().strip()
        if not task_name:
            QtWidgets.QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập Tên Task Segmentation!")
            return

        task_data = {
            'id': self.task_data.get('id'),
            'camera_id': self.camera_id,
            'model_id': self.model_id,
            'task_name': task_name,
            'task_type': 'SEG_INSPECTION',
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
            'overlay_alpha': round(self.slider_alpha.value() / 100.0, 2),
            'draw_contour': self.chk_draw_contour.isChecked(),
            'draw_bbox': self.chk_draw_bbox.isChecked(),
            'area_rules': self.area_rules,
            'relation_rules': self.relation_rules,
            'roi_zones': self.canvas.get_zones(),
            'description': self.txt_desc.text().strip(),
        }

        saved_id = save_seg_task_and_rule(self.cursor, self.connection, task_data, rule_data)
        if not saved_id:
            QtWidgets.QMessageBox.critical(self, "Lỗi Database", "Không thể lưu cấu hình Task Segmentation vào cơ sở dữ liệu!")
            return
        task_data['id'] = saved_id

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
                                    mem_t['seg_rule'] = rule_data
                                    found = True
                                    break
                            if not found:
                                nt = dict(task_data)
                                nt['seg_rule'] = rule_data
                                tlist.append(nt)
        except Exception as e:
            _log.warning("Lỗi đồng bộ RAM Process_Model cho Seg Task: %s", e)

        QtWidgets.QMessageBox.information(
            self, "Thành Công",
            f"Đã lưu thành công Task Segmentation '{task_name}' (ID: {saved_id})!\n"
            f"• {len(self.area_rules)} luật diện tích | {len(self.relation_rules)} toán tử so sánh/che phủ | {len(self.canvas.get_zones())} vùng ROI Mask."
        )
        self.accept()
