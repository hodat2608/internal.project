"""
Module: task_rule_editor_dialog.py
Mục đích: Hộp thoại soạn thảo Task & Luật hình học với mô hình đồ họa tương tác cao cấp (Interactive Visual Bounding Box Canvas).
Tính năng nâng cấp:
1. Đa dạng chế độ quan hệ đối tượng (Instance Scope):
   - 1 vs 1: So sánh trực tiếp 1 đối tượng A với 1 đối tượng B (hoặc hằng số).
   - N vs 1: Tất cả đối tượng mang nhãn A với 1 vùng chứa B (VD: Khay linh kiện / Vùng bao quy chuẩn - bất kỳ đối tượng A nào vượt ra ngoài biên thì báo NG).
   - 1 vs N: 1 đối tượng A với nhiều vùng cấm / vùng giới hạn B (VD: Đối tượng vi phạm vào bất kỳ vùng cấm nào thì báo NG).
   - N vs N: Tất cả đối tượng A với tất cả đối tượng B.
2. Các toán tử không gian mở rộng:
   - INSIDE: Nằm hoàn toàn bên trong (có xét bù trừ margin).
   - OUTSIDE: Nằm hoàn toàn bên ngoài.
   - OVERLAP: Giao nhau / Chạm mép.
3. Mô hình đồ họa tương tác VisualBoxCanvas thời gian thực:
   - Khi chọn N vs 1: Tự động chuyển đổi Box B thành Vùng Chứa Master lớn (Container Master B) và hiển thị các đối tượng A (Đối tượng A1, A2, A3). Kéo A1 ra ngoài vùng chứa lập tức cảnh báo NG đỏ rực thời gian thực!
   - Khi chọn 1 vs N: Hiển thị A và nhiều vùng giới hạn B1, B2. Kéo A vào vùng giới hạn lập tức cảnh báo NG!
   - Kéo di chuyển (Drag) và co giãn kích thước (Resize) mượt mà với HUD Banner hiển thị pixel thời gian thực.
4. Giao diện chuyên nghiệp: Chuẩn hóa màu sắc độ tương phản cao, Combobox chống chói/hover tối ưu, các nút thao tác nổi bật với chữ trắng rõ ràng, dễ bấm.
5. Bảng danh sách Rules đầy đủ cột Chế độ (Scope), Biểu thức, Vế trái, Vế phải, Phán định. Click chọn dòng nào thì giao diện và đồ họa tự động chuyển sang cấu hình theo Rule đó!
"""

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt, QRectF, QPointF, pyqtSignal
from PyQt5.QtGui import QPainter, QColor, QPen, QBrush, QFont, QPainterPath, QPolygonF
import math
from typing import List, Dict, Any, Optional, Tuple
from module_2.StyleSheet import *
PARAM_DISPLAY_NAMES = {
    'FULL_BOX': 'Full Box',
    'X_MIN': 'Left (X min)',
    'X_MAX': 'Right (X max)',
    'Y_MIN': 'Top (Y min)',
    'Y_MAX': 'Bottom (Y max)',
    'CENTER_X': 'Center X',
    'CENTER_Y': 'Center Y',
    'WIDTH': 'Width',
    'HEIGHT': 'Height'
}

OPERATOR_DISPLAY_NAMES = {
    '<': '< (Nhỏ hơn)',
    '<=': '<= (Nhỏ hơn =)',
    '>': '> (Lớn hơn)',
    '>=': '>= (Lớn hơn =)',
    '==': '== (Bằng nhau)',
    '!=': '!= (Khác nhau)',
    'BETWEEN': 'Trong khoảng',
    'INSIDE': 'Trong vùng (INSIDE)',
    'OUTSIDE': 'Ngoài vùng (OUTSIDE)',
    'OVERLAP': 'Giao cắt (OVERLAP)',
    'DIST_X_<': 'Khoảng cách ngang (ΔX) <',
    'DIST_X_<=': 'Khoảng cách ngang (ΔX) <=',
    'DIST_X_>': 'Khoảng cách ngang (ΔX) >',
    'DIST_X_>=': 'Khoảng cách ngang (ΔX) >=',
    'DIST_X_==': 'Khoảng cách ngang (ΔX) ==',
    'DIST_X_!=': 'Khoảng cách ngang (ΔX) !=',
    'DIST_Y_<': 'Khoảng cách dọc (ΔY) <',
    'DIST_Y_<=': 'Khoảng cách dọc (ΔY) <=',
    'DIST_Y_>': 'Khoảng cách dọc (ΔY) >',
    'DIST_Y_>=': 'Khoảng cách dọc (ΔY) >=',
    'DIST_Y_==': 'Khoảng cách dọc (ΔY) ==',
    'DIST_Y_!=': 'Khoảng cách dọc (ΔY) !=',
    'DIST_<': 'Khoảng cách đường thẳng (Cạnh huyền) <',
    'DIST_<=': 'Khoảng cách đường thẳng (Cạnh huyền) <=',
    'DIST_>': 'Khoảng cách đường thẳng (Cạnh huyền) >',
    'DIST_>=': 'Khoảng cách đường thẳng (Cạnh huyền) >=',
    'DIST_==': 'Khoảng cách đường thẳng (Cạnh huyền) ==',
    'DIST_!=': 'Khoảng cách đường thẳng (Cạnh huyền) !='
}

INSTANCE_SCOPE_DISPLAY_NAMES = {
    '1_VS_1': '1 vs 1 (Đơn chiếc: 1 đối tượng A vs 1 đối tượng B)',
    'ALL_A_IN_ONE_B': 'N vs 1 (Tất cả đối tượng A vs 1 vùng chứa B - VD: Khay linh kiện / Vùng bao)',
    'ONE_A_IN_ANY_B': '1 vs N (1 đối tượng A vs Bất kỳ vùng B - VD: Đối tượng vào vùng cấm / vùng giới hạn)',
    'ALL_A_VS_ALL_B': 'N vs N (Tất cả đối tượng A vs Tất cả đối tượng B)'
}

TASK_PLC_MAPPING = {
    "Register": "`assign_register`",
    "Value State": "`Value_State`",
    "Value OK": "`Value_OK`",
    "Value NG": "`Value_NG`",
}


class VisualBoxCanvas(QtWidgets.QWidget):
    """
    Widget đồ họa trực quan mô phỏng không gian đo thị giác công nghiệp.
    - Hỗ trợ các khuôn mẫu mô hình đồ họa động theo Instance Scope (1 vs 1, N vs 1, 1 vs N, N vs N).
    - Hộp nhãn có thể dùng chuột kéo thả (Drag) và co giãn kích thước (Resize).
    - Hiển thị pixel kích thước WxH thời gian thực khi kéo to / thu nhỏ.
    - Phán định trạng thái không gian (INSIDE, OUTSIDE, OVERLAP) và quan hệ tọa độ ngay khi rê chuột.
    """
    hotspot_clicked = pyqtSignal(int, str)  # (box_index: 1 or 2, param_name: str)
    box_geometry_changed = pyqtSignal(int, float, float, float, float)  # (box_idx, x, y, w, h)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(1300, 560)
        self.setMouseTracking(True)
        
        self.label_1_name = "Đối Tượng 1 (Label A)"
        self.label_2_name = "Vùng Quy Chiếu 2 (Label B)"
        self.selected_param_1 = 'X_MIN'
        self.selected_param_2 = 'X_MIN'
        self.operator_str = '<'
        self.condition_true_result = 'NG'
        self.target_type = 'LABEL'
        self.math_op = 'NONE'
        self.math_val = '0'
        self.instance_scope = '1_VS_1'
        self.display_unit = 'px'
        self.mm_per_pixel = 0.2645833

        # Tọa độ và kích thước của 2 box
        self.box1_rect = QRectF(40, 50, 180, 130)
        self.box2_rect = QRectF(290, 50, 180, 130)
        self.front_box = 1

        # Trạng thái tương tác chuột
        self.active_action = None
        self.drag_start_mouse = QPointF()
        self.initial_box_rect = QRectF()
        self.hovered_hotspot = None
        self.hovered_resize = None
        self.hovered_body = None
        self.is_dragging = False

        self.resize_handle_size = 18.0

    def set_unit_config(self, display_unit: str = 'px', mm_per_pixel: float = 0.2645833):
        """Cập nhật đơn vị hiển thị ('px' hoặc 'mm') và hệ số mm/px cho Canvas (tọa độ lõi luôn là pixel)."""
        u = str(display_unit or 'px').strip().lower()
        self.display_unit = u if u in ('px', 'mm') else 'px'
        try:
            k = float(mm_per_pixel)
            self.mm_per_pixel = k if k > 0 else 0.2645833
        except (ValueError, TypeError):
            self.mm_per_pixel = 0.2645833
        self.update()

    def _fmt_len(self, px_val: float, signed: bool = False, int_px: bool = False, with_unit: bool = True) -> str:
        """Định dạng độ dài/tọa độ từ pixel gốc sang px hoặc mm để hiển thị trên Canvas."""
        if self.display_unit == 'mm':
            v = float(px_val) * self.mm_per_pixel
            num = f"{v:+.2f}" if signed else f"{v:.2f}"
            return f"{num} mm" if with_unit else num
        if int_px:
            iv = int(round(px_val))
            num = f"{iv:+d}" if signed else f"{iv}"
        else:
            num = f"{float(px_val):+.1f}" if signed else f"{float(px_val):.1f}"
        return f"{num} px" if with_unit else num

    def _fmt_compact(self, px_val: float, signed: bool = False) -> str:
        """Định dạng gọn không khoảng trắng (VD: 12.5px hoặc 3.31mm)."""
        if self.display_unit == 'mm':
            v = float(px_val) * self.mm_per_pixel
            return f"{v:+.2f}mm" if signed else f"{v:.2f}mm"
        return f"{float(px_val):+.1f}px" if signed else f"{float(px_val):.1f}px"

    def wheelEvent(self, event):
        # Cho phép sự kiện cuộn chuột chuyển tiếp lên QScrollArea bao ngoài một cách mượt mà
        event.ignore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clamp_boxes_to_bounds()

    def _clamp_boxes_to_bounds(self):
        w = float(self.width())
        h = float(self.height())
        if w < 500.0 or h < 350.0:
            # Widget chưa có kích thước hiển thị thật trong layout, không ép co lại làm hỏng tọa độ
            return
        for b_idx in (1, 2):
            r = self.box1_rect if b_idx == 1 else self.box2_rect
            bw = max(70.0, min(r.width(), w - 20.0))
            bh = max(50.0, min(r.height(), h - 20.0))
            bx = max(5.0, min(r.x(), w - bw - 5.0))
            by = max(80.0, min(r.y(), h - bh - 42.0))
            if b_idx == 1:
                self.box1_rect = QRectF(bx, by, bw, bh)
            else:
                self.box2_rect = QRectF(bx, by, bw, bh)

    def get_box_geometry(self, box_idx: int):
        """Lấy tọa độ và kích thước hiện tại (x, y, w, h) của box 1 hoặc box 2."""
        r = self.box1_rect if box_idx == 1 else self.box2_rect
        return (float(r.x()), float(r.y()), float(r.width()), float(r.height()))

    def set_box_geometry(self, box_idx: int, x: float, y: float, w: float, h: float):
        """Thiết lập chính xác tọa độ và kích thước cho box 1 hoặc box 2."""
        req_w = float(x + w + 80.0)
        req_h = float(y + h + 80.0)
        if req_w > self.minimumWidth():
            self.setMinimumWidth(int(req_w))
        if req_h > self.minimumHeight():
            self.setMinimumHeight(int(req_h))
        new_rect = QRectF(float(x), float(y), float(w), float(h))
        if box_idx == 1:
            self.box1_rect = new_rect
        else:
            self.box2_rect = new_rect
        self._clamp_boxes_to_bounds()
        self.update()

    def set_instance_scope(self, scope: str, reset: bool = True):
        """Thiết lập chế độ đối tượng và cấu hình lại đồ họa trực quan theo đúng mô hình."""
        self.instance_scope = scope or '1_VS_1'
        if reset:
            self.reset_positions()
        else:
            self.update()

    def reset_positions(self):
        """Khôi phục vị trí mặc định nằm cân đối hoặc theo khuôn mẫu Scope (bề cao rộng rãi)."""
        self.setMinimumSize(1300, 560)
        w = max(500, self.width())
        h = max(520, self.height())

        if self.instance_scope == 'ALL_A_IN_ONE_B':
            # Master Container B (Vùng chứa quy chiếu) lớn ở trung tâm
            b2_w = min(680.0, max(420.0, w * 0.76))
            b2_h = min(400.0, max(280.0, h * 0.65))
            b2_x = max(20.0, (w - b2_w) / 2)
            b2_y = max(85.0, (h - b2_h) / 2 + 30.0)
            self.box2_rect = QRectF(b2_x, b2_y, b2_w, b2_h)
            
            # Box 1 (Đối tượng A1 - đối tượng tương tác chính) đặt nằm trong vùng chứa
            b1_w = 135.0
            b1_h = 95.0
            self.box1_rect = QRectF(b2_x + 45.0, b2_y + 55.0, b1_w, b1_h)
            self.front_box = 1

        elif self.instance_scope == 'ONE_A_IN_ANY_B':
            # Đối tượng A ở bên trái, Vùng giới hạn B1 ở giữa
            b1_w = 135.0
            b1_h = 95.0
            self.box1_rect = QRectF(w * 0.18 - b1_w / 2, max(95.0, (h - b1_h) / 2 + 20.0), b1_w, b1_h)
            b2_w = 190.0
            b2_h = 145.0
            self.box2_rect = QRectF(w * 0.50 - b2_w / 2, max(95.0, (h - b2_h) / 2 + 20.0), b2_w, b2_h)
            self.front_box = 1

        else:
            # 1 vs 1 tiêu chuẩn & N vs N
            box_w = 190.0
            box_h = 140.0
            y = max(95.0, (h - box_h) / 2 + 15.0)
            self.box1_rect = QRectF(w * 0.25 - box_w / 2, y, box_w, box_h)
            self.box2_rect = QRectF(w * 0.75 - box_w / 2, y, box_w, box_h)

        self.update()

    def set_labels(self, label1: str, label2: str):
        self.label_1_name = label1 or "Nhãn 1"
        self.label_2_name = label2 or "Nhãn 2"
        self.update()

    def set_target_type(self, target_type: str):
        self.target_type = target_type or 'LABEL'
        self.update()

    def set_math_info(self, math_op: str, math_val: str):
        self.math_op = math_op or 'NONE'
        self.math_val = str(math_val if math_val is not None else '0')
        self.update()

    def set_selected_param(self, box_idx: int, param_name: str):
        if box_idx == 1:
            self.selected_param_1 = param_name
        else:
            self.selected_param_2 = param_name
        self.update()

    def set_operator_and_result(self, op: str, result: str):
        self.operator_str = op or '<'
        self.condition_true_result = result or 'NG'
        self.update()

    @staticmethod
    def _is_rect_inside(r1: QRectF, r2: QRectF, margin: float = 0.0) -> bool:
        """Kiểm tra r1 có nằm hoàn toàn bên trong r2 không."""
        return (r1.left() >= (r2.left() - margin) and
                r1.right() <= (r2.right() + margin) and
                r1.top() >= (r2.top() - margin) and
                r1.bottom() <= (r2.bottom() + margin))

    @staticmethod
    def _is_rect_outside(r1: QRectF, r2: QRectF, margin: float = 0.0) -> bool:
        """Kiểm tra r1 có hoàn toàn nằm ngoài r2 không."""
        return (r1.right() < (r2.left() - margin) or
                r1.left() > (r2.right() + margin) or
                r1.bottom() < (r2.top() - margin) or
                r1.top() > (r2.bottom() + margin))

    @staticmethod
    def _is_rect_overlapping(r1: QRectF, r2: QRectF, margin: float = 0.0) -> bool:
        """Kiểm tra r1 và r2 có giao nhau hoặc chạm mép."""
        return not VisualBoxCanvas._is_rect_outside(r1, r2, margin)

    def _get_hotspots(self, rect: QRectF, box_idx: int):
        """Trả về danh sách các điểm neo tương tác trên viền và trong thân box."""
        m = 12
        left_rect = QRectF(rect.left() - m, rect.top() + m, m * 2, rect.height() - m * 2)
        right_rect = QRectF(rect.right() - m, rect.top() + m, m * 2, rect.height() - m * 2)
        top_rect = QRectF(rect.left() + m, rect.top() - m, rect.width() - m * 2, m * 2)
        bottom_rect = QRectF(rect.left() + m, rect.bottom() - m, rect.width() - m * 2, m * 2)
        
        cx, cy = rect.center().x(), rect.center().y()
        center_rect = QRectF(cx - 14, cy - 14, 28, 28)

        # Hotspots cho WIDTH & HEIGHT
        width_hotspot_rect = QRectF(rect.left() + 20, rect.top() + 30, max(20.0, rect.width() - 40), 18)
        height_hotspot_rect = QRectF(rect.left() + 10, rect.top() + 48, 22, max(20.0, rect.height() - 75))

        return [
            (box_idx, 'X_MIN', left_rect, 'Left (X min)'),
            (box_idx, 'X_MAX', right_rect, 'Right (X max)'),
            (box_idx, 'Y_MIN', top_rect, 'Top (Y min)'),
            (box_idx, 'Y_MAX', bottom_rect, 'Bottom (Y max)'),
            (box_idx, 'CENTER_X', center_rect, 'Center'),
            (box_idx, 'WIDTH', width_hotspot_rect, 'Width'),
            (box_idx, 'HEIGHT', height_hotspot_rect, 'Height'),
        ]

    def _get_resize_rect(self, rect: QRectF) -> QRectF:
        """Vùng tay cầm co giãn ở góc dưới bên phải."""
        s = self.resize_handle_size
        return QRectF(rect.right() - s, rect.bottom() - s, s, s)

    def _get_hotspot_point(self, rect: QRectF, param: str) -> QPointF:
        """Lấy tọa độ điểm đại diện cho param để vẽ đường đo nối giữa 2 box."""
        cx = rect.center().x()
        cy = rect.center().y()
        if param in ('X_MIN', 'LEFT'):
            return QPointF(rect.left(), cy)
        elif param in ('X_MAX', 'RIGHT'):
            return QPointF(rect.right(), cy)
        elif param in ('Y_MIN', 'TOP'):
            return QPointF(cx, rect.top() + 24.0)
        elif param in ('Y_MAX', 'BOTTOM'):
            return QPointF(cx, rect.bottom())
        elif param == 'WIDTH':
            return QPointF(rect.right(), rect.top() + 38)
        elif param == 'HEIGHT':
            return QPointF(rect.left() + 20, rect.bottom() - 15)
        else:  # Center / FULL_BOX
            return QPointF(cx, cy)

    def _get_param_value(self, rect: QRectF, param: str) -> float:
        """Trích xuất giá trị số học của tham số từ QRectF thời gian thực."""
        p = (param or '').upper().strip()
        if p in ('X_MIN', 'LEFT'):
            return float(rect.left())
        elif p in ('X_MAX', 'RIGHT'):
            return float(rect.right())
        elif p in ('Y_MIN', 'TOP'):
            return float(rect.top() + 24.0)
        elif p in ('Y_MAX', 'BOTTOM'):
            return float(rect.bottom())
        elif p in ('CENTER_X', 'CX'):
            return float(rect.center().x())
        elif p in ('CENTER_Y', 'CY'):
            return float(rect.center().y())
        elif p in ('WIDTH', 'W'):
            return float(rect.width())
        elif p in ('HEIGHT', 'H'):
            return float(rect.height())
        return 0.0

    def _calculate_edge_distance(self, p1: QPointF, p2: QPointF, param1: str, param2: str, operator_str: str = '') -> Tuple[float, str]:
        """
        Tính khoảng cách giữa 2 điểm neo:
        - Nếu operator là DIST_X_...: abs(p1.x - p2.x) (khoảng cách ngang ΔX)
        - Nếu operator là DIST_Y_...: abs(p1.y - p2.y) (khoảng cách dọc ΔY)
        - Nếu operator là DIST_... (Cạnh huyền / Euclid): math.hypot(ΔX, ΔY)
        - Fallback: nếu cùng trục Y -> ΔY, cùng trục X -> ΔX, khác -> Dist
        """
        op = (operator_str or getattr(self, 'operator_str', '') or '').upper()
        if op.startswith('DIST_X_'):
            return abs(p1.x() - p2.x()), "ΔX"
        elif op.startswith('DIST_Y_'):
            return abs(p1.y() - p2.y()), "ΔY"
        elif op.startswith('DIST_'):
            return math.hypot(p1.x() - p2.x(), p1.y() - p2.y()), "Dist"

        p1_u = (param1 or '').upper()
        p2_u = (param2 or '').upper()
        is_y1 = p1_u in ('Y_MIN', 'TOP', 'Y_MAX', 'BOTTOM')
        is_y2 = p2_u in ('Y_MIN', 'TOP', 'Y_MAX', 'BOTTOM')
        is_x1 = p1_u in ('X_MIN', 'LEFT', 'X_MAX', 'RIGHT')
        is_x2 = p2_u in ('X_MIN', 'LEFT', 'X_MAX', 'RIGHT')

        if is_y1 and is_y2:
            return abs(p1.y() - p2.y()), "ΔY"
        elif is_x1 and is_x2:
            return abs(p1.x() - p2.x()), "ΔX"
        else:
            return math.hypot(p1.x() - p2.x(), p1.y() - p2.y()), "Dist"

    def _paint_coordinate_system(self, painter: QPainter, w: int, h: int):
        """
        Vẽ hệ trục tọa độ 2D CAD chuyên nghiệp lên canvas:
        - Lưới phụ (25px) nét chấm, lưới chính (100px) nét liền mảnh.
        - Thước đo tọa độ pixel (Ruler Ticks & Coordinate Values) dọc theo 2 trục.
        - Hai đường trục chính: Trục X (+X Width →) và Trục Y (+Y Height ↓).
        - Panel Gizmo trực quan ở góc trên bên trái: Gốc O(0,0), mũi tên vector X, Y và chú giải đơn vị pixel.
        """
        # 1. Nền canvas
        painter.fillRect(0, 0, w, h, QColor("#FFFFFF"))

        # 2. Lưới CAD: Lưới phụ (25px) nét chấm, lưới chính (100px) nét liền mảnh
        pen_minor = QPen(QColor("#f1f5f9"), 1, Qt.DotLine)
        pen_major = QPen(QColor("#e2e8f0"), 1, Qt.SolidLine)

        for x in range(25, w, 25):
            painter.setPen(pen_major if (x % 100 == 0) else pen_minor)
            painter.drawLine(x, 0, x, h)
        for y in range(25, h, 25):
            painter.setPen(pen_major if (y % 100 == 0) else pen_minor)
            painter.drawLine(0, y, w, y)

        # 3. Hai đường trục tọa độ chính: Trục X (Top) và Trục Y (Left)
        pen_axis_x = QPen(QColor("#2563eb"), 2, Qt.SolidLine)
        painter.setPen(pen_axis_x)
        painter.drawLine(0, 1, w, 1)

        pen_axis_y = QPen(QColor("#16a34a"), 2, Qt.SolidLine)
        painter.setPen(pen_axis_y)
        painter.drawLine(1, 0, 1, h)

        # Mũi tên đầu trục X (bên phải trên cùng)
        if w > 250:
            arrow_x = w - 10
            painter.setBrush(QBrush(QColor("#2563eb")))
            poly_x = QPolygonF([QPointF(arrow_x, 1), QPointF(arrow_x - 10, -4), QPointF(arrow_x - 10, 6)])
            painter.drawPolygon(poly_x)

        # Mũi tên đầu trục Y (dưới cùng bên trái)
        if h > 180:
            arrow_y = h - 10
            painter.setBrush(QBrush(QColor("#16a34a")))
            poly_y = QPolygonF([QPointF(1, arrow_y), QPointF(-4, arrow_y - 10), QPointF(6, arrow_y - 10)])
            painter.drawPolygon(poly_y)

        # 4. Thước chia vạch và số đo pixel (Ruler Ticks)
        painter.setFont(QFont("Segoe UI", 7, QFont.Bold))

        # Trục X: vạch chia mỗi 100px
        for x in range(100, w - 40, 100):
            painter.setPen(QPen(QColor("#94a3b8"), 1.2))
            painter.drawLine(x, 0, x, 6)
            if x >= 160:
                painter.setPen(QColor("#64748b"))
                tick_lbl = f"{x * self.mm_per_pixel:.1f}" if self.display_unit == 'mm' else f"{x}"
                painter.drawText(QRectF(x - 28, 4, 56, 12), Qt.AlignCenter, tick_lbl)

        # Trục Y: vạch chia mỗi 100px
        for y in range(100, h - 20, 100):
            painter.setPen(QPen(QColor("#94a3b8"), 1.2))
            painter.drawLine(0, y, 6, y)
            painter.setPen(QColor("#64748b"))
            tick_lbl = f"{y * self.mm_per_pixel:.1f}" if self.display_unit == 'mm' else f"{y}"
            painter.drawText(QRectF(8, y - 7, 46, 14), Qt.AlignLeft | Qt.AlignVCenter, tick_lbl)

        # 5. Panel Gizmo Hệ Trục Tọa Độ tại góc trên bên trái (x=10, y=8, w=146, h=58)
        panel_rect = QRectF(10, 8, 146, 58)
        painter.setBrush(QBrush(QColor(255, 255, 255, 245)))
        painter.setPen(QPen(QColor("#cbd5e1"), 1.4))
        painter.drawRoundedRect(panel_rect, 6, 6)

        ox = 28.0
        oy = 34.0

        # Vector trục X trong Gizmo (Xanh dương #2563eb)
        painter.setPen(QPen(QColor("#2563eb"), 2.2))
        painter.setBrush(QBrush(QColor("#2563eb")))
        painter.drawLine(QPointF(ox, oy), QPointF(ox + 34, oy))
        poly_gx = QPolygonF([QPointF(ox + 40, oy), QPointF(ox + 32, oy - 4), QPointF(ox + 32, oy + 4)])
        painter.drawPolygon(poly_gx)

        # Vector trục Y trong Gizmo (Xanh lá #16a34a)
        painter.setPen(QPen(QColor("#16a34a"), 2.2))
        painter.setBrush(QBrush(QColor("#16a34a")))
        painter.drawLine(QPointF(ox, oy), QPointF(ox, oy + 16))
        poly_gy = QPolygonF([QPointF(ox, oy + 22), QPointF(ox - 4, oy + 14), QPointF(ox + 4, oy + 14)])
        painter.drawPolygon(poly_gy)

        # Gốc O(0,0)
        painter.setPen(QPen(QColor("#0f172a"), 1.5))
        painter.setBrush(QBrush(QColor("#ffffff")))
        painter.drawEllipse(QPointF(ox, oy), 3.0, 3.0)

        painter.setFont(QFont("Segoe UI", 7, QFont.Bold))
        painter.setPen(QColor("#0f172a"))
        painter.drawText(QPointF(ox - 14, oy + 3), "O")

        painter.setPen(QColor("#2563eb"))
        painter.drawText(QPointF(ox + 44, oy + 4), "+X")

        painter.setPen(QColor("#16a34a"))
        painter.drawText(QPointF(ox - 8, oy + 22), "+Y")

        painter.setFont(QFont("Segoe UI", 7, QFont.Bold))
        painter.setPen(QColor("#1e293b"))
        painter.drawText(QRectF(14, 10, 138, 13), Qt.AlignLeft, "📐 Image Coordinate (0,0)")

        painter.setFont(QFont("Segoe UI", 7, QFont.Normal))
        painter.setPen(QColor("#475569"))
        painter.drawText(QRectF(74, 23, 78, 12), Qt.AlignLeft, "X: 0 → Width")
        painter.drawText(QRectF(74, 35, 78, 12), Qt.AlignLeft, "Y: 0 ↓ Height")
        unit_caption = "Unit: Millimeter (mm)" if self.display_unit == 'mm' else "Unit: Pixel (px)"
        painter.drawText(QRectF(74, 47, 86, 12), Qt.AlignLeft, unit_caption)

    def _paint_top_status_badge(self, painter: QPainter, width: int, status_text: str, is_pass: bool):
        """Hiển thị ô vuông Status phán định ở phía trên Canvas, tự động tính bề rộng chính xác để không bao giờ bị khuyết chữ OK/NG."""
        status_bg = QColor("#f0fdf4") if is_pass else QColor("#fef2f2")
        status_border = QColor("#22c55e") if is_pass else QColor("#ef4444")
        status_color = QColor("#15803d") if is_pass else QColor("#b91c1c")

        badge_font = QFont("Segoe UI", 9, QFont.Bold)
        painter.setFont(badge_font)
        fm = QtGui.QFontMetrics(badge_font)
        text_w = fm.horizontalAdvance(status_text) if hasattr(fm, 'horizontalAdvance') else fm.width(status_text)
        tw = float(text_w + 38.0)
        th = 28.0

        # Nếu chiều rộng canvas đủ chỗ cho góc tọa độ (160px) và badge
        if width >= (tw + 180.0):
            badge_x = (width + 160.0 - tw) / 2.0
            badge_y = 12.0
        else:
            # Nếu bề ngang hẹp, hạ badge xuống dưới góc tọa độ để có toàn bộ không gian
            tw = min(tw, float(width - 20.0))
            badge_x = max(10.0, (width - tw) / 2.0)
            badge_y = 62.0

        badge_rect = QRectF(badge_x, badge_y, tw, th)

        painter.setBrush(QBrush(status_bg))
        painter.setPen(QPen(status_border, 1.6))
        painter.drawRoundedRect(badge_rect, 6, 6)

        painter.setPen(status_color)
        painter.drawText(badge_rect, Qt.AlignCenter, status_text)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        # 1. Vẽ hệ trục tọa độ 2D CAD chuyên nghiệp và thước đo pixel
        self._paint_coordinate_system(painter, w, h)

        is_spatial = self.operator_str in ('INSIDE', 'OUTSIDE', 'OVERLAP')
        is_distance = self.operator_str.startswith('DIST_')
        is_inside = self._is_rect_inside(self.box1_rect, self.box2_rect)
        is_outside = self._is_rect_outside(self.box1_rect, self.box2_rect)
        is_overlap = self._is_rect_overlapping(self.box1_rect, self.box2_rect)

        # ─────────────────────────────────────────────────────────────────────
        # A. VẼ THEO SCOPE: N vs 1 (TẬP HỢP ĐỐI TƯỢNG TRONG VÙNG GIỚI HẠN - ALL_A_IN_ONE_B)
        # ─────────────────────────────────────────────────────────────────────
        if self.instance_scope == 'ALL_A_IN_ONE_B':
            if self.operator_str == 'INSIDE':
                cond_matched = is_inside
            elif self.operator_str == 'OUTSIDE':
                cond_matched = is_outside
            elif self.operator_str == 'OVERLAP':
                cond_matched = is_overlap
            elif is_distance:
                p1 = self._get_hotspot_point(self.box1_rect, self.selected_param_1)
                p2 = self._get_hotspot_point(self.box2_rect, self.selected_param_2)
                dist_val, _ = self._calculate_edge_distance(p1, p2, self.selected_param_1, self.selected_param_2, self.operator_str)
                try:
                    thresh = float(self.math_val)
                except Exception:
                    thresh = 0.0
                comp_op = self.operator_str.replace('DIST_X_', '').replace('DIST_Y_', '').replace('DIST_', '')
                if comp_op == '<': cond_matched = (dist_val < thresh)
                elif comp_op == '<=': cond_matched = (dist_val <= thresh)
                elif comp_op == '>': cond_matched = (dist_val > thresh)
                elif comp_op == '>=': cond_matched = (dist_val >= thresh)
                elif comp_op in ('==', '='): cond_matched = (abs(dist_val - thresh) < 1.0)
                elif comp_op == '!=': cond_matched = (abs(dist_val - thresh) >= 1.0)
                else: cond_matched = False
            else:
                v1 = self._get_param_value(self.box1_rect, self.selected_param_1)
                v2 = self._get_param_value(self.box2_rect, self.selected_param_2)
                if self.operator_str == '<': cond_matched = (v1 < v2)
                elif self.operator_str == '<=': cond_matched = (v1 <= v2)
                elif self.operator_str == '>': cond_matched = (v1 > v2)
                elif self.operator_str == '>=': cond_matched = (v1 >= v2)
                elif self.operator_str in ('==', '='): cond_matched = (abs(v1 - v2) < 1.0)
                elif self.operator_str == '!=': cond_matched = (abs(v1 - v2) >= 1.0)
                else: cond_matched = True

            box1_pass = (not cond_matched) if (self.condition_true_result == 'NG') else cond_matched

            # 1. Vẽ Vùng Chứa Master B (Box 2)
            self._paint_master_container(painter, self.box2_rect, self.label_2_name)

            # 2. Vẽ 2 Ghost Instances của A đang nằm an toàn trong vùng
            ghost_a2 = QRectF(self.box2_rect.right() - 150, self.box2_rect.top() + 70, 125, 75)
            ghost_a3 = QRectF(self.box2_rect.left() + 45, self.box2_rect.bottom() - 105, 125, 75)
            self._paint_ghost_box(painter, ghost_a2, f"🔹 {self.label_1_name} #2", "✓ Inside zone (OK)", "#16a34a")
            self._paint_ghost_box(painter, ghost_a3, f"🔹 {self.label_1_name} #3", "✓ Inside zone (OK)", "#16a34a")

            # 3. Vẽ Box 1 (Đối tượng A1 - có thể kéo thả tự do)
            color_a1 = QColor("#16a34a") if box1_pass else QColor("#dc2626")
            lbl_a1 = f"🔷 {self.label_1_name} #1"
            custom_center = f"✓ Inside {self.label_2_name}" if is_inside else f"⚠️ OUTSIDE {self.label_2_name}!"
            self._paint_box(painter, self.box1_rect, 1, lbl_a1, color_a1, self.selected_param_1, custom_status=custom_center)

            # Nếu vi phạm vượt biên -> vẽ đường gióng cảnh báo màu đỏ
            if not box1_pass:
                p_c1 = self.box1_rect.center()
                p_c2 = self.box2_rect.center()
                pen_warn = QPen(QColor("#dc2626"), 2, Qt.DashLine)
                painter.setPen(pen_warn)
                painter.drawLine(p_c1, p_c2)

            # Status Badge tổng quan N vs 1 đặt ở phía trên tách xa 2 box
            res_badge = 'VALID (OK)' if box1_pass else 'VIOLATION (NG)'
            status_text = f"MODEL N vs 1: OBJECT GROUP IN CONTAINER  ➔  {res_badge}"
            self._paint_top_status_badge(painter, w, status_text, box1_pass)

        # ─────────────────────────────────────────────────────────────────────
        # B. VẼ THEO SCOPE: 1 vs N (1 ĐỐI TƯỢNG VS NHIỀU VÙNG GIỚI HẠN - ONE_A_IN_ANY_B)
        # ─────────────────────────────────────────────────────────────────────
        elif self.instance_scope == 'ONE_A_IN_ANY_B':
            ghost_b2 = QRectF(self.box2_rect.right() + 35, self.box2_rect.top(), self.box2_rect.width() * 0.9, self.box2_rect.height() * 0.9)
            in_b1 = self._is_rect_overlapping(self.box1_rect, self.box2_rect)
            in_b2 = self._is_rect_overlapping(self.box1_rect, ghost_b2)
            in_any = in_b1 or in_b2

            if self.operator_str in ('INSIDE', 'OVERLAP'):
                cond_matched = in_any
            elif self.operator_str == 'OUTSIDE':
                cond_matched = not in_any
            else:
                cond_matched = True

            box1_pass = (not cond_matched) if (self.condition_true_result == 'NG') else cond_matched

            # 1. Vẽ Ghost Zone B2
            self._paint_ghost_box(painter, ghost_b2, f"🚫 {self.label_2_name} #2", "Boundary Zone #2", "#ea580c")

            # 2. Vẽ Zone B1 (Box 2)
            self._paint_box(painter, self.box2_rect, 2, f"🚫 {self.label_2_name} #1", QColor("#ea580c"), self.selected_param_2)

            # 3. Vẽ Box 1 (Đối tượng A)
            color_a = QColor("#16a34a") if box1_pass else QColor("#dc2626")
            lbl_a = f"🔷 {self.label_1_name}"
            custom_center = "✓ Outside boundary zone (OK)" if not in_any else "⚠️ VIOLATION IN ZONE B (NG)!"
            self._paint_box(painter, self.box1_rect, 1, lbl_a, color_a, self.selected_param_1, custom_status=custom_center)

            # Status Badge tổng quan 1 vs N đặt ở phía trên tách xa 2 box
            res_badge = 'VALID (OK)' if box1_pass else 'VIOLATION (NG)'
            status_text = f"MODEL 1 vs N: 1 OBJECT VS BOUNDARY ZONES  ➔  {res_badge}"
            self._paint_top_status_badge(painter, w, status_text, box1_pass)

        # ─────────────────────────────────────────────────────────────────────
        # C. VẼ THEO SCOPE: 1 vs 1 HOẶC N vs N
        # ─────────────────────────────────────────────────────────────────────
        else:
            if is_spatial:
                if self.operator_str == 'INSIDE':
                    cond_matched = is_inside
                elif self.operator_str == 'OUTSIDE':
                    cond_matched = is_outside
                else:  # OVERLAP
                    cond_matched = is_overlap

                pair_pass = (not cond_matched) if (self.condition_true_result == 'NG') else cond_matched
                line_color = QColor("#16a34a") if pair_pass else QColor("#dc2626")

                # Shading vùng giao nhau nếu có
                if is_overlap:
                    inter_rect = self.box1_rect.intersected(self.box2_rect)
                    if not inter_rect.isEmpty():
                        painter.fillRect(inter_rect, QColor(234, 88, 12, 45))
                        painter.setPen(QPen(QColor("#ea580c"), 1.5, Qt.DotLine))
                        painter.drawRect(inter_rect)

                # Vẽ 2 box
                boxes_to_draw = [2, 1] if self.front_box == 1 else [1, 2]
                for b_idx in boxes_to_draw:
                    if b_idx == 1:
                        self._paint_box(painter, self.box1_rect, 1, self.label_1_name, QColor("#2563eb"), self.selected_param_1)
                    else:
                        is_const = (self.target_type == 'CONSTANT')
                        lbl2_txt = f"CONSTANT: {self.math_val}" if is_const else self.label_2_name
                        color2 = QColor("#7c3aed") if is_const else QColor("#ea580c")
                        self._paint_box(painter, self.box2_rect, 2, lbl2_txt, color2, self.selected_param_2, is_constant=is_const)

                # Badge đặt phía trên, không che 2 box
                res_txt = 'VALID (OK)' if pair_pass else 'VIOLATION (NG)'
                status_text = f"SPATIAL MODEL: {self.label_1_name} [{self.operator_str}] {self.label_2_name}  ➔  {res_txt}"
                self._paint_top_status_badge(painter, w, status_text, pair_pass)

            elif is_distance:
                # ── BÀI TOÁN KHOẢNG CÁCH GIỮA 2 CẠNH TÙY CHỌN (NGANG ΔX, DỌC ΔY, ĐƯỜNG THẲNG EUCLID) ──
                p1 = self._get_hotspot_point(self.box1_rect, self.selected_param_1)
                p2 = self._get_hotspot_point(self.box2_rect, self.selected_param_2)

                dist_val, dist_label = self._calculate_edge_distance(p1, p2, self.selected_param_1, self.selected_param_2, self.operator_str)
                try:
                    thresh = float(self.math_val)
                except Exception:
                    thresh = 0.0

                comp_op = self.operator_str.replace('DIST_X_', '').replace('DIST_Y_', '').replace('DIST_', '')
                if comp_op == '<': cond_matched = (dist_val < thresh)
                elif comp_op == '<=': cond_matched = (dist_val <= thresh)
                elif comp_op == '>': cond_matched = (dist_val > thresh)
                elif comp_op == '>=': cond_matched = (dist_val >= thresh)
                elif comp_op in ('==', '='): cond_matched = (abs(dist_val - thresh) < 1.0)
                elif comp_op == '!=': cond_matched = (abs(dist_val - thresh) >= 1.0)
                else: cond_matched = False

                pair_pass = (not cond_matched) if (self.condition_true_result == 'NG') else cond_matched
                line_color = QColor("#16a34a") if pair_pass else QColor("#dc2626")

                # Vẽ đường đo kích thước theo đúng phương đã chọn
                pen_line = QPen(line_color, 2, Qt.DashLine)
                pen_guide = QPen(QColor(148, 163, 184, 180), 1, Qt.DotLine)  # Đường gióng mờ xám

                if self.operator_str.startswith('DIST_X_'):
                    # ── PHƯƠNG NGANG ΔX ──
                    y_meas = p1.y()
                    painter.setPen(pen_line)
                    painter.drawLine(QPointF(p1.x(), y_meas), QPointF(p2.x(), y_meas))
                    # 2 vạch chặn đứng ở 2 đầu
                    pen_cap = QPen(line_color, 2.5)
                    painter.setPen(pen_cap)
                    painter.drawLine(QPointF(p1.x(), y_meas - 8), QPointF(p1.x(), y_meas + 8))
                    painter.drawLine(QPointF(p2.x(), y_meas - 8), QPointF(p2.x(), y_meas + 8))
                    # Đường gióng dọc từ p2 tới đường đo nếu p2.y khác y_meas
                    if abs(p2.y() - y_meas) > 2:
                        painter.setPen(pen_guide)
                        painter.drawLine(QPointF(p2.x(), y_meas), p2)
                    mid_p = QPointF((p1.x() + p2.x()) / 2, y_meas)

                elif self.operator_str.startswith('DIST_Y_'):
                    # ── PHƯƠNG DỌC ΔY ──
                    x_meas = p1.x()
                    painter.setPen(pen_line)
                    painter.drawLine(QPointF(x_meas, p1.y()), QPointF(x_meas, p2.y()))
                    # 2 vạch chặn ngang ở 2 đầu
                    pen_cap = QPen(line_color, 2.5)
                    painter.setPen(pen_cap)
                    painter.drawLine(QPointF(x_meas - 8, p1.y()), QPointF(x_meas + 8, p1.y()))
                    painter.drawLine(QPointF(x_meas - 8, p2.y()), QPointF(x_meas + 8, p2.y()))
                    # Đường gióng ngang từ p2 tới đường đo nếu p2.x khác x_meas
                    if abs(p2.x() - x_meas) > 2:
                        painter.setPen(pen_guide)
                        painter.drawLine(QPointF(x_meas, p2.y()), p2)
                    mid_p = QPointF(x_meas, (p1.y() + p2.y()) / 2)

                else:
                    # ── ĐƯỜNG THẲNG / CẠNH HUYỀN (EUCLID) ──
                    painter.setPen(pen_line)
                    painter.drawLine(p1, p2)
                    mid_p = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2)

                # Vẽ 2 chấm tròn điểm neo
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(line_color))
                painter.drawEllipse(p1, 5, 5)
                painter.drawEllipse(p2, 5, 5)

                # Mini tag d = ... px/mm nhỏ gọn hiển thị ngay cạnh nét đứt (không che lấp cạnh)
                d_txt = f"{dist_label}: {self._fmt_compact(dist_val)}"
                painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                tw_m = max(58.0, float(len(d_txt) * 6.8 + 12))
                th_m = 18.0
                m_rect = QRectF(mid_p.x() - tw_m / 2, mid_p.y() - th_m / 2, tw_m, th_m)
                painter.setBrush(QBrush(QColor("#ffffff")))
                painter.setPen(QPen(line_color, 1.2))
                painter.drawRoundedRect(m_rect, 4, 4)
                painter.setPen(line_color)
                painter.drawText(m_rect, Qt.AlignCenter, d_txt)

                # Vẽ 2 box
                boxes_to_draw = [2, 1] if self.front_box == 1 else [1, 2]
                for b_idx in boxes_to_draw:
                    if b_idx == 1:
                        self._paint_box(painter, self.box1_rect, 1, self.label_1_name, QColor("#2563eb"), self.selected_param_1)
                    else:
                        self._paint_box(painter, self.box2_rect, 2, self.label_2_name, QColor("#ea580c"), self.selected_param_2)

                # Badge trạng thái đầy đủ đưa lên phía trên, xa 2 box
                res_txt = 'VALID (OK)' if pair_pass else 'VIOLATION (NG)'
                if self.operator_str.startswith('DIST_X_'):
                    op_title = "DISTANCE X (ΔX)"
                elif self.operator_str.startswith('DIST_Y_'):
                    op_title = "DISTANCE Y (ΔY)"
                else:
                    op_title = "DISTANCE (EUCLID)"
                status_text = f"{op_title} [{self.selected_param_1} ➔ {self.selected_param_2}]: {self._fmt_compact(dist_val)} {comp_op} {self._fmt_compact(thresh)}  ➔  {res_txt}"
                self._paint_top_status_badge(painter, w, status_text, pair_pass)

            else:
                # ── PHÉP ĐO SỐ HỌC TỌA ĐỘ TIÊU CHUẨN (<, <=, >, >=, ==, !=, BETWEEN) ──
                p1 = self._get_hotspot_point(self.box1_rect, self.selected_param_1)
                if self.target_type == 'CONSTANT':
                    p2 = QPointF(self.box2_rect.left(), self.box2_rect.center().y())
                else:
                    p2 = self._get_hotspot_point(self.box2_rect, self.selected_param_2)

                # TÍNH TOÁN GIÁ TRỊ THỰC TẾ THỜI GIAN THỰC (LIVE UPDATE) KHI KÉO THẢ BOX (luôn tính trên gốc Pixel)
                lhs_val = self._get_param_value(self.box1_rect, self.selected_param_1)
                if self.target_type == 'LABEL':
                    rhs_base = self._get_param_value(self.box2_rect, self.selected_param_2)
                    rhs_display = f"{self.selected_param_2}({self._fmt_compact(rhs_base)})"
                else:
                    try:
                        rhs_base = float(self.math_val)
                    except Exception:
                        rhs_base = 0.0
                    rhs_display = f"CONSTANT({self._fmt_compact(rhs_base)})"

                try:
                    offset_num = float(self.math_val) if self.target_type == 'LABEL' else 0.0
                except Exception:
                    offset_num = 0.0

                if self.target_type == 'LABEL' and self.math_op != 'NONE':
                    if self.math_op == '+': rhs_val = rhs_base + offset_num
                    elif self.math_op == '-': rhs_val = rhs_base - offset_num
                    elif self.math_op == '*': rhs_val = rhs_base * offset_num
                    elif self.math_op == '/': rhs_val = rhs_base / offset_num if abs(offset_num) > 1e-6 else rhs_base
                    else: rhs_val = rhs_base
                    if self.math_op in ('+', '-'):
                        math_display = f" {self.math_op} {self._fmt_compact(offset_num)}"
                    else:
                        math_display = f" {self.math_op} {offset_num:g}"
                else:
                    rhs_val = rhs_base
                    math_display = ""

                # Phán định điều kiện thời gian thực
                if self.operator_str == '<': cond_matched = (lhs_val < rhs_val)
                elif self.operator_str == '<=': cond_matched = (lhs_val <= rhs_val)
                elif self.operator_str == '>': cond_matched = (lhs_val > rhs_val)
                elif self.operator_str == '>=': cond_matched = (lhs_val >= rhs_val)
                elif self.operator_str in ('==', '='): cond_matched = (abs(lhs_val - rhs_val) < 1.0)
                elif self.operator_str == '!=': cond_matched = (abs(lhs_val - rhs_val) >= 1.0)
                elif self.operator_str == 'BETWEEN': cond_matched = (rhs_val <= lhs_val <= rhs_val)
                else: cond_matched = False

                pair_pass = (not cond_matched) if (self.condition_true_result == 'NG') else cond_matched
                line_color = QColor("#16a34a") if pair_pass else QColor("#dc2626")

                # Vẽ nét đứt đo tọa độ nối 2 điểm neo
                pen_line = QPen(line_color, 2, Qt.DashLine)
                painter.setPen(pen_line)
                painter.drawLine(p1, p2)

                painter.setBrush(QBrush(line_color))
                painter.drawEllipse(p1, 5, 5)
                painter.drawEllipse(p2, 5, 5)

                # Mini tag Δ = ... px/mm nhỏ gọn cạnh nét đứt (không che lấp 2 box)
                line_len = math.hypot(p1.x() - p2.x(), p1.y() - p2.y())
                if line_len > 40:
                    mid_p = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2)
                    delta_v = lhs_val - rhs_val
                    delta_txt = f"Δ = {self._fmt_compact(delta_v, signed=True)}"
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    tw_m = max(56.0, float(len(delta_txt) * 6.8 + 10))
                    th_m = 18.0
                    m_rect = QRectF(mid_p.x() - tw_m / 2, mid_p.y() - th_m / 2, tw_m, th_m)
                    painter.setBrush(QBrush(QColor("#ffffff")))
                    painter.setPen(QPen(line_color, 1.2))
                    painter.drawRoundedRect(m_rect, 4, 4)
                    painter.setPen(line_color)
                    painter.drawText(m_rect, Qt.AlignCenter, delta_txt)

                # Vẽ 2 box
                boxes_to_draw = [2, 1] if self.front_box == 1 else [1, 2]
                for b_idx in boxes_to_draw:
                    if b_idx == 1:
                        self._paint_box(painter, self.box1_rect, 1, self.label_1_name, QColor("#2563eb"), self.selected_param_1)
                    else:
                        is_const = (self.target_type == 'CONSTANT')
                        lbl2_txt = f"CONSTANT: {self._fmt_compact(rhs_base)}" if is_const else self.label_2_name
                        color2 = QColor("#7c3aed") if is_const else QColor("#ea580c")
                        self._paint_box(painter, self.box2_rect, 2, lbl2_txt, color2, self.selected_param_2, is_constant=is_const)

                # Badge đặt phía trên, xa 2 box
                res_txt = 'VALID (OK)' if pair_pass else 'VIOLATION (NG)'
                status_text = f"COORDINATE: {self.selected_param_1}({self._fmt_compact(lhs_val)}) {self.operator_str} {rhs_display}{math_display}  ➔  {res_txt}"
                self._paint_top_status_badge(painter, w, status_text, pair_pass)

        # 4. HUD Banner hiển thị Pixel thời gian thực khi kéo to thu nhỏ hoặc di chuyển
        self._paint_hud_banner(painter, w, h)

        # 5. Viền định hình Viewport CAD (Không tô nền đè lên nội dung)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#cbd5e1"), 1.5))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def _paint_master_container(self, painter: QPainter, rect: QRectF, label_name: str):
        """Vẽ Vùng Chứa Master sang trọng với nét đứt high-tech và badge."""
        painter.setBrush(QBrush(QColor(234, 88, 12, 20)))
        pen_border = QPen(QColor("#ea580c"), 2.2, Qt.DashLine)
        painter.setPen(pen_border)
        painter.drawRoundedRect(rect, 10, 10)

        # Header Title Bar
        header_h = 26.0
        header_rect = QRectF(rect.left(), rect.top(), rect.width(), header_h)
        painter.setBrush(QBrush(QColor("#ea580c")))
        painter.setPen(Qt.NoPen)
        path = QPainterPath()
        path.addRoundedRect(header_rect, 10, 10)
        painter.drawPath(path)

        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.setPen(QColor("#ffffff"))
        painter.drawText(header_rect, Qt.AlignCenter, f"📦 MASTER CONTAINER (Boundary Zone B): {label_name}")

        # Badge góc đáy
        sub_badge_rect = QRectF(rect.left() + 10, rect.bottom() - 24, rect.width() - 20, 18)
        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        painter.setPen(QColor("#c2410c"))
        painter.drawText(sub_badge_rect, Qt.AlignLeft, "📐 MASTER BOUNDARY CONTAINER (1 Zone contains multiple objects A)")

    def _paint_ghost_box(self, painter: QPainter, rect: QRectF, title: str, subtitle: str, color_hex: str = "#a6e3a1"):
        """Vẽ các box đại diện phụ (Ghost Instances) cho mô hình N vs 1 hoặc 1 vs N."""
        theme_col = QColor(color_hex)
        painter.setBrush(QBrush(QColor(theme_col.red(), theme_col.green(), theme_col.blue(), 25)))
        painter.setPen(QPen(theme_col, 1.5, Qt.DotLine))
        painter.drawRoundedRect(rect, 6, 6)

        hdr_rect = QRectF(rect.left(), rect.top(), rect.width(), 20)
        painter.setBrush(QBrush(QColor(theme_col.red(), theme_col.green(), theme_col.blue(), 140)))
        painter.setPen(Qt.NoPen)
        path = QPainterPath()
        path.addRoundedRect(hdr_rect, 6, 6)
        painter.drawPath(path)

        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        painter.setPen(QColor("#ffffff"))
        painter.drawText(hdr_rect, Qt.AlignCenter, title)

        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(theme_col)
        body_rect = QRectF(rect.left() + 2, rect.top() + 22, rect.width() - 4, rect.height() - 24)
        painter.drawText(body_rect, Qt.AlignCenter, subtitle)

    def _get_default_hud_text(self) -> str:
        if self.instance_scope == 'ALL_A_IN_ONE_B':
            box1_in_box2 = self._is_rect_inside(self.box1_rect, self.box2_rect)
            if self.operator_str == 'INSIDE' and self.condition_true_result == 'NG':
                return "✅ ALL OBJECTS A INSIDE ZONE B ➔ VALID (OK)" if box1_in_box2 else "🚨 WARNING: OBJECT A1 OUTSIDE ZONE B ➔ VIOLATION (NG)!"
            elif self.operator_str == 'OUTSIDE' and self.condition_true_result == 'NG':
                return "🚨 WARNING: OBJECT A1 OUTSIDE ZONE B ➔ VIOLATION (NG)!" if not box1_in_box2 else "✅ ALL OBJECTS A INSIDE ZONE B ➔ VALID (OK)"
            return "🎯 N vs 1 (Object Group & Container): Try dragging [Label A1] outside zone B to test live evaluation!"
        elif self.instance_scope == 'ONE_A_IN_ANY_B':
            return "🎯 1 vs N (1 Object & Multiple Zones): Try dragging [Label A] into restricted zones B to test warning!"
        else:
            return "🖱️ Drag body to MOVE | Drag bottom-right (📐) to RESIZE | Click edge to SELECT PARAM"

    def _paint_hud_banner(self, painter: QPainter, width: int, height: int):
        """Hiển thị Banner thông số Pixel động và hướng dẫn thao tác nổi ở góc dưới đáy Canvas."""
        if self.active_action:
            action_type = self.active_action[0]
            box_idx = self.active_action[1]
            target_rect = self.box1_rect if box_idx == 1 else self.box2_rect

            if action_type == 'RESIZE':
                w_now = target_rect.width()
                h_now = target_rect.height()
                dw = w_now - self.initial_box_rect.width()
                dh = h_now - self.initial_box_rect.height()
                u_lbl = "mm" if self.display_unit == 'mm' else "px"
                hud_text = (
                    f"📐 RESIZING LABEL {box_idx}: {self._fmt_len(w_now, int_px=True, with_unit=False)} × "
                    f"{self._fmt_len(h_now, int_px=True, with_unit=False)} {u_lbl}  "
                    f"(Delta: ΔW {self._fmt_len(dw, signed=True, int_px=True)}, ΔH {self._fmt_len(dh, signed=True, int_px=True)})"
                )
                hud_color = QColor("#b45309")
                border_color = QColor("#f59e0b")
            elif action_type in ('DRAG', 'HOTSPOT_OR_DRAG') and self.is_dragging:
                x_now = target_rect.x()
                y_now = target_rect.y()
                dx = x_now - self.initial_box_rect.x()
                dy = y_now - self.initial_box_rect.y()
                hud_text = (
                    f"📍 MOVING LABEL {box_idx}: X = {self._fmt_len(x_now, int_px=True)}, Y = {self._fmt_len(y_now, int_px=True)}  "
                    f"(Offset: ΔX {self._fmt_len(dx, signed=True, int_px=True)}, ΔY {self._fmt_len(dy, signed=True, int_px=True)})"
                )
                hud_color = QColor("#1d4ed8")
                border_color = QColor("#3b82f6")
            else:
                hud_text = self._get_default_hud_text()
                hud_color = QColor("#475569")
                border_color = QColor("#cbd5e1")
        else:
            hud_text = self._get_default_hud_text()
            hud_color = QColor("#475569")
            border_color = QColor("#cbd5e1")

        hud_font = QFont("Segoe UI", 9, QFont.Bold)
        painter.setFont(hud_font)
        fm = QtGui.QFontMetrics(hud_font)
        text_w = fm.horizontalAdvance(hud_text) if hasattr(fm, 'horizontalAdvance') else fm.width(hud_text)
        bw = float(text_w + 36.0)
        bh = 26.0

        # Đặt banner nổi ở đáy Canvas để HOÀN TOÀN KHÔNG che lấp Top Status Badge (HUD phán định) và thước đo ở trên
        hud_x = max(10.0, (width - bw) / 2.0)
        hud_y = float(height - bh - 10.0)
        hud_rect = QRectF(hud_x, hud_y, bw, bh)

        # Nền trắng đổ bóng nhẹ, bo tròn thanh thoát
        painter.setBrush(QBrush(QColor(255, 255, 255, 245)))
        painter.setPen(QPen(border_color, 1.4))
        painter.drawRoundedRect(hud_rect, 6, 6)

        painter.setPen(hud_color)
        painter.drawText(hud_rect, Qt.AlignCenter, hud_text)

    def _paint_box(self, painter: QPainter, rect: QRectF, box_idx: int, label_text: str, theme_color: QColor, selected_param: str, is_constant: bool = False, custom_status: Optional[str] = None):
        is_active_box = (self.active_action and self.active_action[1] == box_idx)

        # Body Fill & Border
        alpha = 45 if is_active_box else 30
        painter.setBrush(QBrush(QColor(theme_color.red(), theme_color.green(), theme_color.blue(), alpha)))
        border_pen = QPen(theme_color, 2.5 if is_active_box else 1.8)
        painter.setPen(border_pen)
        painter.drawRoundedRect(rect, 8, 8)

        # Header Title Bar
        header_h = 24.0
        header_rect = QRectF(rect.left(), rect.top(), rect.width(), header_h)
        painter.setBrush(QBrush(QColor(theme_color.red(), theme_color.green(), theme_color.blue(), 200)))
        painter.setPen(Qt.NoPen)
        path = QPainterPath()
        path.addRoundedRect(header_rect, 8, 8)
        painter.drawPath(path)

        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.setPen(QColor("#ffffff"))
        tag = label_text if (label_text.startswith("🔷") or label_text.startswith("🚫") or is_constant) else f"Label {box_idx}: {label_text}"
        painter.drawText(header_rect, Qt.AlignCenter, tag)

        # Vẽ các Hotspots cạnh (nếu không phải là constant và không phải FULL_BOX)
        if not is_constant and selected_param != 'FULL_BOX':
            hotspots = self._get_hotspots(rect, box_idx)
            for b_idx, param, h_rect, desc in hotspots:
                if param in ('WIDTH', 'HEIGHT'):
                    continue

                is_selected = (selected_param == param or (selected_param == 'CENTER_Y' and param == 'CENTER_X'))
                is_hovered = (self.hovered_hotspot == (b_idx, param))

                if is_selected:
                    dot_color = QColor("#16a34a")
                    line_pen = QPen(QColor("#16a34a"), 4)
                elif is_hovered:
                    dot_color = QColor("#d97706")
                    line_pen = QPen(QColor("#d97706"), 3)
                else:
                    dot_color = theme_color
                    line_pen = QPen(theme_color, 2)

                if param == 'X_MIN':
                    painter.setPen(line_pen)
                    painter.drawLine(QPointF(rect.left(), rect.top() + header_h), QPointF(rect.left(), rect.bottom()))
                    painter.setBrush(QBrush(dot_color))
                    painter.drawEllipse(QPointF(rect.left(), rect.center().y()), 5, 5)
                elif param == 'X_MAX':
                    painter.setPen(line_pen)
                    painter.drawLine(QPointF(rect.right(), rect.top() + header_h), QPointF(rect.right(), rect.bottom()))
                    painter.setBrush(QBrush(dot_color))
                    painter.drawEllipse(QPointF(rect.right(), rect.center().y()), 5, 5)
                elif param == 'Y_MIN':
                    painter.setPen(line_pen)
                    painter.drawLine(QPointF(rect.left(), rect.top() + header_h), QPointF(rect.right(), rect.top() + header_h))
                    painter.setBrush(QBrush(dot_color))
                    painter.drawEllipse(QPointF(rect.center().x(), rect.top() + header_h), 5, 5)
                elif param == 'Y_MAX':
                    painter.setPen(line_pen)
                    painter.drawLine(QPointF(rect.left(), rect.bottom()), QPointF(rect.right(), rect.bottom()))
                    painter.setBrush(QBrush(dot_color))
                    painter.drawEllipse(QPointF(rect.center().x(), rect.bottom()), 5, 5)
                elif param == 'CENTER_X':
                    painter.setPen(line_pen)
                    painter.setBrush(QBrush(dot_color))
                    painter.drawEllipse(rect.center(), 6, 6)

        # Hiển thị đường đo kích thước nếu chọn WIDTH hoặc HEIGHT
        cur_w = int(rect.width())
        cur_h = int(rect.height())
        cur_x = int(rect.x())
        cur_y = int(rect.y())

        if selected_param == 'WIDTH':
            dim_y = rect.top() + 45
            painter.setPen(QPen(QColor("#16a34a"), 2, Qt.SolidLine))
            painter.drawLine(QPointF(rect.left() + 6, dim_y), QPointF(rect.right() - 6, dim_y))
            painter.drawLine(QPointF(rect.left() + 6, dim_y), QPointF(rect.left() + 12, dim_y - 4))
            painter.drawLine(QPointF(rect.left() + 6, dim_y), QPointF(rect.left() + 12, dim_y + 4))
            painter.drawLine(QPointF(rect.right() - 6, dim_y), QPointF(rect.right() - 12, dim_y - 4))
            painter.drawLine(QPointF(rect.right() - 6, dim_y), QPointF(rect.right() - 12, dim_y + 4))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.setPen(QColor("#15803d"))
            painter.drawText(QRectF(rect.left(), dim_y - 14, rect.width(), 14), Qt.AlignCenter, f"↔ WIDTH: {self._fmt_len(cur_w, int_px=True)}")

        elif selected_param == 'HEIGHT':
            dim_x = rect.left() + 26
            painter.setPen(QPen(QColor("#16a34a"), 2, Qt.SolidLine))
            painter.drawLine(QPointF(dim_x, rect.top() + header_h + 4), QPointF(dim_x, rect.bottom() - 28))
            painter.drawLine(QPointF(dim_x, rect.top() + header_h + 4), QPointF(dim_x - 4, rect.top() + header_h + 10))
            painter.drawLine(QPointF(dim_x, rect.top() + header_h + 4), QPointF(dim_x + 4, rect.top() + header_h + 10))
            painter.drawLine(QPointF(dim_x, rect.bottom() - 28), QPointF(dim_x - 4, rect.bottom() - 34))
            painter.drawLine(QPointF(dim_x, rect.bottom() - 28), QPointF(dim_x + 4, rect.bottom() - 34))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.setPen(QColor("#15803d"))
            painter.drawText(QRectF(dim_x + 4, rect.center().y() - 10, rect.width() - dim_x - 10, 20), Qt.AlignLeft, f"↕ HEIGHT:\n{self._fmt_len(cur_h, int_px=True)}")

        # Cạnh đang chọn text ở giữa hoặc custom status
        painter.setFont(QFont("Segoe UI", 10, QFont.Bold if custom_status else QFont.Normal))
        painter.setPen(theme_color if custom_status else QColor("#1e293b"))
        status_text = custom_status or (f"Edge: {PARAM_DISPLAY_NAMES.get(selected_param, selected_param)}" if selected_param not in ('WIDTH', 'HEIGHT') else "")
        if status_text:
            painter.drawText(QRectF(rect.left() + 4, rect.top() + header_h + 6, rect.width() - 8, 20), Qt.AlignCenter, status_text)

        # Tay cầm Resize ở góc dưới bên phải
        resize_rect = self._get_resize_rect(rect)
        is_resize_hover = (self.hovered_resize == box_idx)
        resize_color = QColor("#f59e0b") if is_resize_hover else theme_color
        painter.setPen(QPen(resize_color, 2))
        painter.setBrush(QBrush(QColor(resize_color.red(), resize_color.green(), resize_color.blue(), 140)))
        painter.drawRoundedRect(resize_rect, 4, 4)

        rx = resize_rect.right()
        ry = resize_rect.bottom()
        painter.setPen(QPen(QColor("#ffffff"), 1.8))
        painter.drawLine(int(rx - 4), int(ry - 12), int(rx - 12), int(ry - 4))
        painter.drawLine(int(rx - 4), int(ry - 8), int(rx - 8), int(ry - 4))
        painter.drawLine(int(rx - 4), int(ry - 4), int(rx - 4), int(ry - 4))

        # Badge Kích thước Pixel Thời Gian Thực ở đáy box
        size_badge_rect = QRectF(rect.left() + 6, rect.bottom() - 24, rect.width() - self.resize_handle_size - 10, 20)
        is_resizing_this = (self.active_action and self.active_action[0] == 'RESIZE' and self.active_action[1] == box_idx)
        
        if is_resizing_this:
            painter.setBrush(QBrush(QColor("#313244")))
            painter.setPen(QPen(QColor("#f9e2af"), 1.5))
            text_color = QColor("#f9e2af")
        elif is_active_box:
            painter.setBrush(QBrush(QColor("#181825")))
            painter.setPen(QPen(QColor("#89b4fa"), 1.2))
            text_color = QColor("#89dceb")
        else:
            painter.setBrush(QBrush(QColor("#11111b")))
            painter.setPen(QPen(QColor("#45475a"), 1))
            text_color = QColor("#89b4fa")

        painter.drawRoundedRect(size_badge_rect, 4, 4)
        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        painter.setPen(text_color)
        u_lbl = "mm" if self.display_unit == 'mm' else "px"
        w_s = self._fmt_len(cur_w, int_px=True, with_unit=False)
        h_s = self._fmt_len(cur_h, int_px=True, with_unit=False)
        x_s = self._fmt_len(cur_x, int_px=True, with_unit=False)
        y_s = self._fmt_len(cur_y, int_px=True, with_unit=False)
        painter.drawText(size_badge_rect, Qt.AlignCenter, f"📐 {w_s} × {h_s} {u_lbl}  (X:{x_s}, Y:{y_s})")

    # ─────────────────────────────────────────────────────────────────────────
    # Xử lý Tương tác Chuột: Drag Move & Resize Co Giãn
    # ─────────────────────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        pos = event.pos()
        self.drag_start_mouse = QPointF(pos)
        self.is_dragging = False

        check_order = [1, 2] if self.front_box == 1 else [2, 1]

        # 1. Kiểm tra bấm vào Tay cầm Resize
        for idx in check_order:
            r = self.box1_rect if idx == 1 else self.box2_rect
            if self._get_resize_rect(r).contains(QPointF(pos)):
                self.active_action = ('RESIZE', idx)
                self.front_box = idx
                self.initial_box_rect = QRectF(r)
                self.update()
                return

        # 2. Kiểm tra bấm vào Điểm Hotspot cạnh
        for idx in check_order:
            r = self.box1_rect if idx == 1 else self.box2_rect
            for b_idx, param, h_rect, _ in self._get_hotspots(r, idx):
                if h_rect.contains(QPointF(pos)):
                    self.active_action = ('HOTSPOT_OR_DRAG', idx, param)
                    self.front_box = idx
                    self.initial_box_rect = QRectF(r)
                    self.update()
                    return

        # 3. Kiểm tra bấm vào Thân box để di chuyển
        for idx in check_order:
            r = self.box1_rect if idx == 1 else self.box2_rect
            if r.contains(QPointF(pos)):
                self.active_action = ('DRAG', idx)
                self.front_box = idx
                self.initial_box_rect = QRectF(r)
                self.update()
                return

        self.active_action = None

    def mouseMoveEvent(self, event):
        pos = event.pos()
        
        if self.active_action:
            delta_x = pos.x() - self.drag_start_mouse.x()
            delta_y = pos.y() - self.drag_start_mouse.y()
            if abs(delta_x) > 3 or abs(delta_y) > 3:
                self.is_dragging = True

            action_type = self.active_action[0]
            box_idx = self.active_action[1]

            if action_type == 'RESIZE':
                new_w = max(70.0, self.initial_box_rect.width() + delta_x)
                new_h = max(50.0, self.initial_box_rect.height() + delta_y)

                # Tự động mở rộng Canvas khi kéo co giãn sát hoặc vượt mép phải / đáy
                req_w = self.initial_box_rect.left() + new_w + 60.0
                req_h = self.initial_box_rect.top() + new_h + 60.0
                if req_w > self.width():
                    self.setMinimumWidth(int(req_w + 100))
                if req_h > self.height():
                    self.setMinimumHeight(int(req_h + 100))

                new_w = min(new_w, self.width() - self.initial_box_rect.left() - 5.0)
                new_h = min(new_h, self.height() - self.initial_box_rect.top() - 5.0)

                if box_idx == 1:
                    self.box1_rect.setWidth(new_w)
                    self.box1_rect.setHeight(new_h)
                    self.box_geometry_changed.emit(1, self.box1_rect.x(), self.box1_rect.y(), new_w, new_h)
                else:
                    self.box2_rect.setWidth(new_w)
                    self.box2_rect.setHeight(new_h)
                    self.box_geometry_changed.emit(2, self.box2_rect.x(), self.box2_rect.y(), new_w, new_h)
                self.update()
                return

            elif action_type in ('DRAG', 'HOTSPOT_OR_DRAG'):
                new_x = self.initial_box_rect.x() + delta_x
                new_y = self.initial_box_rect.y() + delta_y
                curr_w = self.initial_box_rect.width()
                curr_h = self.initial_box_rect.height()

                # Tự động mở rộng Canvas khi kéo di chuyển box sát hoặc vượt mép phải / đáy
                req_w = new_x + curr_w + 60.0
                req_h = new_y + curr_h + 60.0
                if req_w > self.width():
                    self.setMinimumWidth(int(req_w + 100))
                if req_h > self.height():
                    self.setMinimumHeight(int(req_h + 100))

                new_x = max(5.0, min(new_x, self.width() - curr_w - 5.0))
                new_y = max(80.0, min(new_y, self.height() - curr_h - 42.0))

                if box_idx == 1:
                    self.box1_rect.moveTopLeft(QPointF(new_x, new_y))
                    self.box_geometry_changed.emit(1, new_x, new_y, curr_w, curr_h)
                else:
                    self.box2_rect.moveTopLeft(QPointF(new_x, new_y))
                    self.box_geometry_changed.emit(2, new_x, new_y, curr_w, curr_h)
                self.update()
                return

        # Cập nhật con trỏ chuột
        new_hover_resize = None
        new_hover_hotspot = None
        new_hover_body = None

        check_order = [1, 2] if self.front_box == 1 else [2, 1]
        for idx in check_order:
            r = self.box1_rect if idx == 1 else self.box2_rect
            if self._get_resize_rect(r).contains(QPointF(pos)):
                new_hover_resize = idx
                break
            for b_idx, param, h_rect, _ in self._get_hotspots(r, idx):
                if h_rect.contains(QPointF(pos)):
                    new_hover_hotspot = (b_idx, param)
                    break
            if new_hover_hotspot:
                break
            if r.contains(QPointF(pos)):
                new_hover_body = idx
                break

        self.hovered_resize = new_hover_resize
        self.hovered_hotspot = new_hover_hotspot
        self.hovered_body = new_hover_body

        if new_hover_resize:
            self.setCursor(Qt.SizeFDiagCursor)
        elif new_hover_hotspot:
            self.setCursor(Qt.PointingHandCursor)
        elif new_hover_body:
            self.setCursor(Qt.SizeAllCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.active_action and self.active_action[0] == 'HOTSPOT_OR_DRAG' and not self.is_dragging:
                box_idx = self.active_action[1]
                param_name = self.active_action[2]
                self.set_selected_param(box_idx, param_name)
                self.hotspot_clicked.emit(box_idx, param_name)

            self.active_action = None
            self.is_dragging = False
            self.update()


# ─────────────────────────────────────────────────────────────────────────────
# TaskRuleEditorDialog
# ─────────────────────────────────────────────────────────────────────────────

class FlowLayout(QtWidgets.QLayout):
    """
    Layout tự động xếp các nhóm đối tượng trên cùng 1 hàng theo kích thước tự nhiên.
    Khi bề ngang không đủ chỗ hoặc cửa sổ thu nhỏ, các nhóm đối tượng tự động xuống dòng
    một cách mượt mà, chuyên nghiệp mà không bị kéo giãn quá cỡ.
    """
    def __init__(self, parent=None, margin=0, spacing=8):
        super().__init__(parent)
        if parent is not None:
            self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)
        self.itemList = []

    def __del__(self):
        item = self.takeAt(0)
        while item:
            item = self.takeAt(0)

    def addItem(self, item):
        self.itemList.append(item)

    def count(self):
        return len(self.itemList)

    def itemAt(self, index):
        if 0 <= index < len(self.itemList):
            return self.itemList[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self.itemList):
            return self.itemList.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QtCore.QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self.itemList:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QtCore.QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        effective_rect = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective_rect.x()
        y = effective_rect.y()
        line_height = 0
        spacing = self.spacing()

        for item in self.itemList:
            wid = item.widget()
            space_x = spacing
            space_y = spacing
            item_w = item.sizeHint().width()
            item_h = item.sizeHint().height()

            if wid:
                if wid.maximumWidth() < 16777215:
                    item_w = min(item_w, wid.maximumWidth())
                if wid.minimumWidth() > 0:
                    item_w = max(item_w, wid.minimumWidth())
                if wid.maximumHeight() < 16777215:
                    item_h = min(item_h, wid.maximumHeight())
                if wid.minimumHeight() > 0:
                    item_h = max(item_h, wid.minimumHeight())

            next_x = x + item_w + space_x
            if next_x - space_x > effective_rect.right() and line_height > 0:
                x = effective_rect.x()
                y = y + line_height + space_y
                next_x = x + item_w + space_x
                line_height = 0

            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), QtCore.QSize(item_w, item_h)))

            x = next_x
            line_height = max(line_height, item_h)

        return y + line_height - rect.y() + margins.bottom()


class TaskRuleEditorDialog(QtWidgets.QDialog):
    """
    Hộp thoại chính để cấu hình toàn diện Task và danh sách các Rules hình học công nghiệp.
    Hỗ trợ đầy đủ các Scope: 1 vs 1, N vs 1 (Tập hợp đối tượng trong vùng chứa), 1 vs N, N vs N.
    """
    def __init__(self, camera_id: int, task_data: Optional[Dict[str, Any]] = None,
                 rules_data: Optional[List[Dict[str, Any]]] = None,
                 available_labels: Optional[List[str]] = None,
                 preselected_labels: Optional[List[str]] = None,
                 cursor=None, connection=None, parent=None,
                 model_id: Optional[int] = None, **kwargs):
        super().__init__(parent)
        self.camera_id = camera_id
        self.model_id = model_id if model_id is not None else kwargs.get('model_id', None)
        self.task_data = task_data or kwargs.get('task_data') or {}
        if self.model_id is None and self.task_data:
            self.model_id = self.task_data.get('model_id')
        if self.model_id is None and parent and hasattr(parent, 'model_id'):
            self.model_id = getattr(parent, 'model_id', None)

        if self.camera_id is not None:
            c_clean = str(self.camera_id).lower().replace('camera-', '').replace('built-in-', '').strip()
            if c_clean.isdigit():
                self.camera_id = int(c_clean)
        if self.model_id is not None:
            m_clean = str(self.model_id).lower().replace('model-', '').replace('model', '').strip()
            if m_clean.isdigit():
                self.model_id = int(m_clean)

        self.rules_list: List[Dict[str, Any]] = list(rules_data) if rules_data else []
        self.available_labels = available_labels or []
        self.preselected_labels = preselected_labels or []
        from module_3.config_version_manager import get_raw_mysql_connection, get_safe_cursor
        self.connection = get_raw_mysql_connection(connection) or connection
        self.cursor = get_safe_cursor(cursor, self.connection) or cursor

        if self.cursor and self.camera_id and self.model_id is not None:
            try:
                from module_3.task_calculator_db import get_available_labels_for_camera
                model_labels = get_available_labels_for_camera(self.cursor, self.camera_id, self.model_id)
                if model_labels is not None:
                    self.available_labels = model_labels
            except Exception:
                pass

        self.editing_rule_index: Optional[int] = None
        self._is_populating = False
        self._updating_unit = False
        self._current_display_unit = 'px'
        self._current_mm_per_px = 0.2645833

        title_suffix = f" [Model ID: {self.model_id}]" if self.model_id else ""
        self.setWindowTitle(f"Geometric Task Editor-{title_suffix}")
        self.setFont(QFont("Segoe UI", 10))
        self.resize(1200, 920)

        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowMinMaxButtonsHint
            | Qt.WindowCloseButtonHint
        )
        self.setWindowState(Qt.WindowMaximized)

        self.setStyleSheet(TaskRuleEditorDialog_Style)

        self.init_ui()
        self.populate_data()

    def init_ui(self):
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setSpacing(6)
        main_layout.setContentsMargins(6, 6, 6, 6)

        # Scroll Area
        self.scroll_area = QtWidgets.QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll_area.setStyleSheet(TaskRuleEditorDialog_Style_init_ui)

        scroll_content = QtWidgets.QWidget()
        content_layout = QtWidgets.QVBoxLayout(scroll_content)
        content_layout.setSpacing(14)
        content_layout.setContentsMargins(8, 8, 14, 8)

        # 1. GROUPBOX THÔNG TIN CHUNG TASK & PLC
        group_task = QtWidgets.QGroupBox("1. Cấu hình Task && Tín hiệu PLC")
        # Dùng 2 hàng QHBoxLayout thay cho 4-cột QGridLayout để label luôn gần combobox
        vlayout_task = QtWidgets.QVBoxLayout(group_task)
        vlayout_task.setSpacing(8)
        vlayout_task.setContentsMargins(12, 16, 12, 10)

        # --- Hàng 1: Tên Task | Loại Task ---
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(10)

        lbl_task_name = QtWidgets.QLabel("Tên Task:")
        lbl_task_name.setFixedWidth(70)
        row1.addWidget(lbl_task_name)
        self.line_task_name = QtWidgets.QLineEdit()
        self.line_task_name.setPlaceholderText("...")
        self.line_task_name.setMinimumWidth(160)
        self.line_task_name.setMaximumWidth(280)
        row1.addWidget(self.line_task_name)

        self.chk_task_enabled = QtWidgets.QCheckBox("Kích hoạt [✓]")
        self.chk_task_enabled.setChecked(True)
        self.chk_task_enabled.setStyleSheet("color: #15803d; font-weight: bold;")
        row1.addWidget(self.chk_task_enabled)

        row1.addSpacing(14)
        self.chk_show_overlay_text = QtWidgets.QCheckBox("Hiển thị kết quả tính toán")
        self.chk_show_overlay_text.setChecked(True)
        self.chk_show_overlay_text.setStyleSheet("color: #0369a1; font-weight: 600;")
        self.chk_show_overlay_text.setToolTip(
            "Tích chọn để vẽ (putText) chuỗi dữ liệu kết quả đo của Task này trực tiếp lên ảnh.\n"
            "Bỏ tích để ẩn chữ trên ảnh khi 1 Model dùng nhiều Task (tránh che đối tượng); "
            "kết quả vẫn luôn hiển thị đầy đủ trên bảng INSPECTION HUD."
        )
        row1.addWidget(self.chk_show_overlay_text)

        row1.addSpacing(24)
        lbl_task_type = QtWidgets.QLabel("Loại Task:")
        lbl_task_type.setFixedWidth(68)
        row1.addWidget(lbl_task_type)
        self.combo_task_type = QtWidgets.QComboBox()
        self.combo_task_type.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_task_type.setMinimumWidth(260)
        self.combo_task_type.setMaximumWidth(380)
        self.combo_task_type.addItem("So sánh Tọa độ & Không gian (RELATION_COORDINATE)", "RELATION_COORDINATE")
        self.combo_task_type.addItem("Đo Khoảng cách (DISTANCE_CALC)", "DISTANCE")
        self.combo_task_type.addItem("Biểu thức Tùy chỉnh (CUSTOM_EXPRESSION)", "CUSTOM_EXPRESSION")
        row1.addWidget(self.combo_task_type)
        row1.addStretch()
        vlayout_task.addLayout(row1)

        # --- Hàng 2: PLC Register | Value State/OK/NG | Đánh giá tổng ---
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(10)

        lbl_plc_reg = QtWidgets.QLabel("PLC Register:")
        lbl_plc_reg.setMinimumWidth(100)
        row2.addWidget(lbl_plc_reg)
        self.line_plc_register = QtWidgets.QLineEdit()
        self.line_plc_register.setPlaceholderText("Để trống nếu không gửi")
        self.line_plc_register.setMinimumWidth(120)
        self.line_plc_register.setMaximumWidth(160)
        row2.addWidget(self.line_plc_register)

        row2.addSpacing(16)
        row2.addWidget(QtWidgets.QLabel("Value State:"))
        self.spin_plc_state = QtWidgets.QSpinBox()
        self.spin_plc_state.setRange(-32768, 32767)
        self.spin_plc_state.setValue(1)
        self.spin_plc_state.setAlignment(Qt.AlignCenter)
        self.spin_plc_state.setFixedWidth(65)
        self.spin_plc_state.setToolTip("🎯 Giá trị trạng thái ban đầu của thanh ghi (Value State)")
        row2.addWidget(self.spin_plc_state)

        row2.addSpacing(6)
        row2.addWidget(QtWidgets.QLabel("Value OK:"))
        self.spin_plc_on = QtWidgets.QSpinBox()
        self.spin_plc_on.setRange(-32768, 32767)
        self.spin_plc_on.setValue(1)
        self.spin_plc_on.setAlignment(Qt.AlignCenter)
        self.spin_plc_on.setFixedWidth(65)
        self.spin_plc_on.setToolTip("✔ Giá trị gửi đến PLC khi Task đạt chuẩn (Value OK)")
        row2.addWidget(self.spin_plc_on)

        row2.addSpacing(6)
        row2.addWidget(QtWidgets.QLabel("Value NG:"))
        self.spin_plc_off = QtWidgets.QSpinBox()
        self.spin_plc_off.setRange(-32768, 32767)
        self.spin_plc_off.setValue(0)
        self.spin_plc_off.setAlignment(Qt.AlignCenter)
        self.spin_plc_off.setFixedWidth(65)
        self.spin_plc_off.setToolTip("✘ Giá trị gửi đến PLC khi Task vi phạm (Value NG)")
        row2.addWidget(self.spin_plc_off)

        row2.addSpacing(24)
        lbl_logic = QtWidgets.QLabel("Đánh giá tổng:")
        row2.addWidget(lbl_logic)
        self.combo_logic = QtWidgets.QComboBox()
        self.combo_logic.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_logic.setMinimumWidth(200)
        self.combo_logic.setMaximumWidth(260)
        self.combo_logic.addItem("Tất cả Rule phải đạt (AND)", "ALL_PASS")
        self.combo_logic.addItem("Chỉ cần 1 Rule vi phạm là NG (OR)", "ANY_FAIL")
        row2.addWidget(self.combo_logic)
        row2.addStretch()
        vlayout_task.addLayout(row2)

        content_layout.addWidget(group_task)

        # 1A. GROUPBOX RIÊNG: PHẠM VI ÁP DỤNG (TASK - MODEL / TASK - SHOT)
        group_scope = QtWidgets.QGroupBox("🎯 Phạm Vi Áp Dụng (Task - Model / Task - Shot)")
        vlayout_scope = QtWidgets.QVBoxLayout(group_scope)
        vlayout_scope.setSpacing(6)
        vlayout_scope.setContentsMargins(12, 14, 12, 10)
        from module_3.task_shot_scope_widget import TaskShotScopeWidget, resolve_camera_max_shots
        _cam_max_shots = resolve_camera_max_shots(self.cursor, self.camera_id, min_default=4)
        self.shot_scope_widget = TaskShotScopeWidget(max_shots=_cam_max_shots, parent=group_scope)
        vlayout_scope.addWidget(self.shot_scope_widget)
        content_layout.addWidget(group_scope)

        # 1B. GROUPBOX QUY ĐỔI & ĐƠN VỊ HIỂN THỊ (QUICK CONVERT: PIXEL ⇄ MILLIMETER & DPI)
        group_unit = QtWidgets.QGroupBox("📏 Quy Đổi && Đơn Vị Hiển Thị (Quick Convert: Pixel ⇄ Millimeter)")
        vlayout_unit = QtWidgets.QVBoxLayout(group_unit)
        vlayout_unit.setSpacing(8)
        vlayout_unit.setContentsMargins(12, 14, 12, 10)

        # Hàng 1: Option 1 (1 px = ? mm) + Option 3 (Đơn vị hiển thị: Pixel / Millimeter)
        u_row1 = QtWidgets.QHBoxLayout()
        u_row1.setSpacing(10)

        lbl_px_cap = QtWidgets.QLabel("PIXELS (PX):")
        lbl_px_cap.setStyleSheet("font-weight: 700; color: #475569;")
        u_row1.addWidget(lbl_px_cap)

        self.line_ref_px = QtWidgets.QLineEdit("1")
        self.line_ref_px.setReadOnly(True)
        self.line_ref_px.setAlignment(Qt.AlignCenter)
        self.line_ref_px.setFixedWidth(72)
        self.line_ref_px.setStyleSheet(
            "background-color: #f8fafc; color: #0f172a; font-weight: bold; "
            "border: 1px solid #cbd5e1; border-radius: 4px; padding: 4px;"
        )
        u_row1.addWidget(self.line_ref_px)

        lbl_eq = QtWidgets.QLabel("=")
        lbl_eq.setStyleSheet("font-weight: 700; font-size: 12pt; color: #334155;")
        u_row1.addWidget(lbl_eq)

        lbl_mm_cap = QtWidgets.QLabel("MILLIMETERS (MM):")
        lbl_mm_cap.setStyleSheet("font-weight: 700; color: #475569;")
        u_row1.addWidget(lbl_mm_cap)

        self.spin_mm_per_px = QtWidgets.QDoubleSpinBox()
        self.spin_mm_per_px.setDecimals(7)
        self.spin_mm_per_px.setRange(0.0000001, 1000.0)
        self.spin_mm_per_px.setSingleStep(0.001)
        self.spin_mm_per_px.setValue(0.2645833)
        self.spin_mm_per_px.setFixedWidth(155)
        self.spin_mm_per_px.setToolTip(
            "Hệ số quy đổi thực tế: 1 pixel bằng bao nhiêu mm.\n"
            "Mặc định theo chuẩn quốc tế: 1 px = 0.2645833 mm (tại 96 DPI).\n"
            "Có thể nhập trực tiếp giá trị đo thực tế từ thước/mẫu chuẩn trên camera."
        )
        u_row1.addWidget(self.spin_mm_per_px)

        u_row1.addSpacing(26)
        lbl_unit_sel = QtWidgets.QLabel("Đơn vị hiển thị:")
        lbl_unit_sel.setStyleSheet("font-weight: 700; color: #0f172a;")
        u_row1.addWidget(lbl_unit_sel)

        self.combo_display_unit = QtWidgets.QComboBox()
        self.combo_display_unit.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_display_unit.setMinimumWidth(165)
        self.combo_display_unit.addItem("Pixel (px)", "px")
        self.combo_display_unit.addItem("Millimeter (mm)", "mm")
        self.combo_display_unit.setToolTip(
            "Chọn đơn vị hiển thị cho mô hình đồ họa, bảng Rules, kết quả vẽ lên ảnh và HUD.\n"
            "Lưu ý: Mọi tọa độ và phép tính lõi trong hệ thống luôn lấy Pixel làm gốc."
        )
        u_row1.addWidget(self.combo_display_unit)
        u_row1.addStretch()
        vlayout_unit.addLayout(u_row1)

        # Hàng 2: Option 2 (DPI + 5 nút preset 72, 96, 150, 300, 600 giống mẫu QUICK CONVERT)
        u_row2 = QtWidgets.QHBoxLayout()
        u_row2.setSpacing(8)

        lbl_dpi_cap = QtWidgets.QLabel("DPI:")
        lbl_dpi_cap.setStyleSheet("font-weight: 700; color: #475569;")
        lbl_dpi_cap.setFixedWidth(36)
        u_row2.addWidget(lbl_dpi_cap)

        self.spin_dpi = QtWidgets.QSpinBox()
        self.spin_dpi.setRange(1, 10000)
        self.spin_dpi.setValue(96)
        self.spin_dpi.setAlignment(Qt.AlignCenter)
        self.spin_dpi.setFixedWidth(84)
        self.spin_dpi.setToolTip("Mật độ điểm ảnh DPI (1 inch = 25.4 mm ⇒ 1 px = 25.4 / DPI mm).")
        u_row2.addWidget(self.spin_dpi)

        self._dpi_preset_buttons: Dict[int, QtWidgets.QPushButton] = {}
        for dpi_v in (72, 96, 150, 300, 600):
            btn_d = QtWidgets.QPushButton(str(dpi_v))
            btn_d.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
            btn_d.setFixedSize(56, 28)
            btn_d.clicked.connect(lambda _checked=False, dv=dpi_v: self._on_dpi_preset_clicked(dv))
            self._dpi_preset_buttons[dpi_v] = btn_d
            u_row2.addWidget(btn_d)

        u_row2.addSpacing(12)
        lbl_dpi_hint = QtWidgets.QLabel("Mặc định theo quy ước quốc tế: 96 DPI.")
        lbl_dpi_hint.setStyleSheet("color: #64748b; font-size: 9pt; font-style: italic;")
        u_row2.addWidget(lbl_dpi_hint)
        u_row2.addStretch()
        vlayout_unit.addLayout(u_row2)

        content_layout.addWidget(group_unit)

        # 2. GROUPBOX MÔ HÌNH ĐỒ HỌA TRỰC QUAN & SOẠN THẢO LUẬT
        group_rule = QtWidgets.QGroupBox("2. Mô Hình Đồ Họa Đa Đối Tượng (Interactive Canvas)")
        vlayout_rule = QtWidgets.QVBoxLayout(group_rule)
        vlayout_rule.setSpacing(10)

        # Chọn 2 Nhãn mục tiêu + Nút Reset vị trí Canvas
        layout_label_select = QtWidgets.QHBoxLayout()
        layout_label_select.setSpacing(8)
        layout_label_select.addWidget(QtWidgets.QLabel("🔵 Chọn Nhãn 1 (Label A):"))
        self.combo_label_1 = QtWidgets.QComboBox()
        self.combo_label_1.setEditable(True)
        self.combo_label_1.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_label_1.setMinimumWidth(150)
        self.combo_label_1.setMaximumWidth(240)
        layout_label_select.addWidget(self.combo_label_1)

        layout_label_select.addSpacing(16)
        layout_label_select.addWidget(QtWidgets.QLabel("🟠 Chọn Nhãn 2 (Label B):"))
        self.combo_label_2 = QtWidgets.QComboBox()
        self.combo_label_2.setEditable(True)
        self.combo_label_2.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_label_2.setMinimumWidth(150)
        self.combo_label_2.setMaximumWidth(240)
        layout_label_select.addWidget(self.combo_label_2)

        layout_label_select.addSpacing(16)
        self.btn_reset_canvas = QtWidgets.QPushButton("↺ Đặt lại vị trí")
        self.btn_reset_canvas.setObjectName("btnResetCanvas")
        self.btn_reset_canvas.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_reset_canvas.setToolTip("Khôi phục vị trí mặc định theo khuôn mẫu mô hình đang chọn")
        self.btn_reset_canvas.setFixedWidth(120)
        self.btn_reset_canvas.setFixedHeight(32)
        self.btn_reset_canvas.setStyleSheet(btn_reset_canvas_setStyleSheet)
        self.btn_reset_canvas.clicked.connect(self.on_reset_canvas_clicked)
        layout_label_select.addWidget(self.btn_reset_canvas)
        layout_label_select.addStretch()

        vlayout_rule.addLayout(layout_label_select)

        # CHỌN CHẾ ĐỘ QUAN HỆ ĐỐI TƯỢNG (INSTANCE SCOPE)
        layout_scope = QtWidgets.QHBoxLayout()
        layout_scope.setSpacing(8)
        layout_scope.addWidget(QtWidgets.QLabel("🔍 Chế độ quan hệ đối tượng (Scope):"))
        self.combo_instance_scope = QtWidgets.QComboBox()
        self.combo_instance_scope.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_instance_scope.setMinimumWidth(260)
        self.combo_instance_scope.setMaximumWidth(400)
        for k, v in INSTANCE_SCOPE_DISPLAY_NAMES.items():
            self.combo_instance_scope.addItem(v, k)
        layout_scope.addWidget(self.combo_instance_scope)
        layout_scope.addStretch()
        vlayout_rule.addLayout(layout_scope)

        self.lbl_scope_hint = QtWidgets.QLabel()
        self.lbl_scope_hint.setStyleSheet("color: #2563eb; font-size: 10pt; font-style: italic; margin-bottom: 2px;")
        self.lbl_scope_hint.setWordWrap(True)
        vlayout_rule.addWidget(self.lbl_scope_hint)

        # Widget Visual Canvas tương tác kéo thả & co giãn đặt trong QScrollArea chuyên dụng
        self.visual_canvas = VisualBoxCanvas()

        self.canvas_scroll = QtWidgets.QScrollArea()
        self.canvas_scroll.setObjectName("canvasScrollArea")
        self.canvas_scroll.setWidgetResizable(True)
        self.canvas_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.canvas_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.canvas_scroll.setMinimumHeight(440)
        self.canvas_scroll.setStyleSheet("""
            QScrollArea#canvasScrollArea {
                background-color: #ffffff;
                border: 1.5px solid #cbd5e1;
                border-radius: 6px;
            }
            QScrollBar:vertical {
                background-color: #f8fafc;
                width: 11px;
                border-radius: 5px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background-color: #cbd5e1;
                min-height: 25px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical:hover {
                background-color: #94a3b8;
            }
            QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {
                height: 0px;
            }
            QScrollBar:horizontal {
                background-color: #f8fafc;
                height: 11px;
                border-radius: 5px;
                margin: 0px;
            }
            QScrollBar::handle:horizontal {
                background-color: #cbd5e1;
                min-width: 25px;
                border-radius: 5px;
            }
            QScrollBar::handle:horizontal:hover {
                background-color: #94a3b8;
            }
            QScrollBar::sub-line:horizontal, QScrollBar::add-line:horizontal {
                width: 0px;
            }
        """)
        self.canvas_scroll.setWidget(self.visual_canvas)
        vlayout_rule.addWidget(self.canvas_scroll)

        # Thanh thiết lập biểu thức quy tắc (Rule Expression Builder - FlowLayout xếp gọn trên 1 hàng)
        expr_frame = QtWidgets.QFrame()
        expr_frame.setObjectName("exprFrame")
        expr_frame.setStyleSheet(expr_frame_setStyleSheet)
        flow_expr = FlowLayout(expr_frame, margin=4, spacing=10)

        def _make_group_box(*widgets, spacing=5):
            box = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(box)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(spacing)
            layout.setAlignment(Qt.AlignVCenter)
            for w in widgets:
                layout.addWidget(w)
            return box

        # 1. Nhóm Vế Trái (LHS)
        lbl_lhs = QtWidgets.QLabel("Vế Trái:")
        lbl_lhs.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.combo_param_1 = QtWidgets.QComboBox()
        self.combo_param_1.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_param_1.setMinimumWidth(200)
        self.combo_param_1.setMaximumWidth(200)
        for k, v in PARAM_DISPLAY_NAMES.items():
            self.combo_param_1.addItem(v, k)
        box_lhs = _make_group_box(lbl_lhs, self.combo_param_1)
        flow_expr.addWidget(box_lhs)

        # 2. Nhóm Toán tử so sánh
        lbl_op = QtWidgets.QLabel("Toán tử:")
        lbl_op.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.combo_operator = QtWidgets.QComboBox()
        self.combo_operator.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_operator.setMinimumWidth(160)
        self.combo_operator.setMaximumWidth(240)
        self.combo_operator.setMaxVisibleItems(10)
        for k, v in OPERATOR_DISPLAY_NAMES.items():
            self.combo_operator.addItem(v, k)
        box_op = _make_group_box(lbl_op, self.combo_operator)
        flow_expr.addWidget(box_op)

        # 3. Nhóm Vế Phải (RHS)
        lbl_rhs = QtWidgets.QLabel("Vế Phải:")
        lbl_rhs.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.combo_target_type = QtWidgets.QComboBox()
        self.combo_target_type.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_target_type.setMinimumWidth(140)
        self.combo_target_type.setMaximumWidth(180)
        self.combo_target_type.addItem("So với B", "LABEL")
        self.combo_target_type.addItem("Số cố định", "CONSTANT")

        self.combo_param_2 = QtWidgets.QComboBox()
        self.combo_param_2.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_param_2.setMinimumWidth(140)
        self.combo_param_2.setMaximumWidth(180)
        for k, v in PARAM_DISPLAY_NAMES.items():
            self.combo_param_2.addItem(v, k)
        box_rhs = _make_group_box(lbl_rhs, self.combo_target_type, self.combo_param_2)
        flow_expr.addWidget(box_rhs)

        # 4. Nhóm Bù trừ / Dung sai (Math Offset)
        self.lbl_math_op = QtWidgets.QLabel("Bù trừ:")
        self.lbl_math_op.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.combo_math_op = QtWidgets.QComboBox()
        self.combo_math_op.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_math_op.setMinimumWidth(140)
        self.combo_math_op.setMaximumWidth(180)
        self.combo_math_op.addItem("Không", "NONE")
        self.combo_math_op.addItem("+ (Cộng)", "+")
        self.combo_math_op.addItem("- (Trừ)", "-")
        self.combo_math_op.addItem("* (Nhân)", "*")
        self.combo_math_op.addItem("/ (Chia)", "/")

        self.lbl_math_val = QtWidgets.QLabel("± (px):")
        self.lbl_math_val.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.line_math_val = QtWidgets.QLineEdit("0")
        self.line_math_val.setAlignment(Qt.AlignCenter)
        self.line_math_val.setMinimumWidth(140)
        self.line_math_val.setMaximumWidth(180)
        self.line_math_val.setPlaceholderText("0")
        box_math = _make_group_box(self.lbl_math_op, self.combo_math_op, self.lbl_math_val, self.line_math_val)
        flow_expr.addWidget(box_math)

        # 5. Nhóm Kết quả phán định (True Result)
        lbl_res = QtWidgets.QLabel("Phán định:")
        lbl_res.setStyleSheet("font-weight: bold; color: #1e293b;")
        self.combo_true_result = QtWidgets.QComboBox()
        self.combo_true_result.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.combo_true_result.setMinimumWidth(140)
        self.combo_true_result.setMaximumWidth(180)
        self.combo_true_result.addItem("Đánh giá NG", "NG")
        self.combo_true_result.addItem("Đánh giá OK", "OK")
        box_res = _make_group_box(lbl_res, self.combo_true_result)
        flow_expr.addWidget(box_res)

        # 6. Nhóm Thao tác Rule (Thêm mới & Cập nhật)
        self.btn_add_rule = QtWidgets.QPushButton("+ Thêm Mới")
        self.btn_add_rule.setObjectName("btnAddRule")
        self.btn_add_rule.setToolTip("Thêm một rule mới vào danh sách")
        self.btn_add_rule.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_add_rule.setFixedHeight(32)
        self.btn_add_rule.setMinimumWidth(120)
        self.btn_add_rule.setMaximumWidth(120)
        self.btn_add_rule.setStyleSheet(btn_add_rule_setStyleSheet)

        self.btn_update_rule = QtWidgets.QPushButton("💾 Cập Nhật")
        self.btn_update_rule.setObjectName("btnUpdateRule")
        self.btn_update_rule.setToolTip("Cập nhật lại rule đang chọn trên bảng")
        self.btn_update_rule.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_update_rule.setFixedHeight(32)
        self.btn_update_rule.setMinimumWidth(140)
        self.btn_update_rule.setMaximumWidth(140)
        self.btn_update_rule.setStyleSheet(btn_update_rule_setStyleSheet)
        box_actions = _make_group_box(self.btn_add_rule, self.btn_update_rule, spacing=6)
        flow_expr.addWidget(box_actions)

        vlayout_rule.addWidget(expr_frame)
        content_layout.addWidget(group_rule)

        # 3. BẢNG DANH SÁCH RULES CỦA TASK
        group_table = QtWidgets.QGroupBox("3. Danh sách các Quy Tắc (Rules) trong Task này (Nhấp vào dòng để chỉnh sửa && xem mô hình)")
        vlayout_table = QtWidgets.QVBoxLayout(group_table)

        self.table_rules = QtWidgets.QTableWidget(0, 6)
        self.table_rules.setHorizontalHeaderLabels([
            "STT", "Chế độ (Scope)", "Biểu Thức Quy Tắc (Rule)", "Vế Trái (LHS)", "Toán Tử & Vế Phải (RHS)", "Phán Định"
        ])
        self.table_rules.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table_rules.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        self.table_rules.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        self.table_rules.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.table_rules.horizontalHeader().setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.table_rules.horizontalHeader().setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeToContents)
        self.table_rules.verticalHeader().setDefaultSectionSize(32)
        self.table_rules.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table_rules.setAlternatingRowColors(True)
        self.table_rules.setMinimumHeight(280)
        vlayout_table.addWidget(self.table_rules)

        content_layout.addWidget(group_table)

        self.scroll_area.setWidget(scroll_content)
        main_layout.addWidget(self.scroll_area, 1)

        # 4. ACTION BUTTONS BOTTOM
        bottom_frame = QtWidgets.QFrame()
        bottom_frame.setObjectName("bottomFrame")
        bottom_frame.setStyleSheet(bottom_frame_setStyleSheet)
        layout_bottom = QtWidgets.QHBoxLayout(bottom_frame)
        layout_bottom.setContentsMargins(8, 4, 8, 4)

        self.btn_delete_rule = QtWidgets.QPushButton("🗑️ Xóa Rule đã chọn")
        self.btn_delete_rule.setObjectName("btnDeleteRule")
        self.btn_delete_rule.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_delete_rule.setFixedHeight(34)
        self.btn_delete_rule.setMinimumWidth(150)
        self.btn_delete_rule.setStyleSheet(btn_delete_rule_setStyleSheet)
        layout_bottom.addWidget(self.btn_delete_rule)

        layout_bottom.addStretch()

        self.btn_cancel = QtWidgets.QPushButton("Hủy Bỏ")
        self.btn_cancel.setObjectName("btnCancel")
        self.btn_cancel.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setMinimumWidth(100)
        self.btn_cancel.setStyleSheet(btn_cancel_setStyleSheet)
        self.btn_cancel.clicked.connect(self.reject)
        layout_bottom.addWidget(self.btn_cancel)

        self.btn_save = QtWidgets.QPushButton("💾 Lưu Task && Áp Dụng")
        self.btn_save.setObjectName("btnSave")
        self.btn_save.setCursor(QtGui.QCursor(Qt.PointingHandCursor))
        self.btn_save.setFixedHeight(34)
        self.btn_save.setMinimumWidth(160)
        self.btn_save.setStyleSheet(btn_save_setStyleSheet)
        self.btn_save.clicked.connect(self.save_task)
        layout_bottom.addWidget(self.btn_save)

        main_layout.addWidget(bottom_frame)

        # Chống hover trắng và thiết lập View chuẩn cho tất cả Combobox
        all_combos = [
            self.combo_label_1, self.combo_label_2, self.combo_task_type, self.combo_logic,
            self.combo_display_unit,
            self.combo_instance_scope, self.combo_param_1, self.combo_operator,
            self.combo_target_type, self.combo_param_2, self.combo_math_op, self.combo_true_result
        ]
        for cb in all_combos:
            view = QtWidgets.QListView()
            cb.setView(view)
            cb.setMaxVisibleItems(10)
            view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            view.setAutoScroll(True)
            min_w = 340 if cb is self.combo_operator else max(cb.minimumWidth(), 200)
            view.setMinimumWidth(min_w)

        for ed_cb in (self.combo_label_1, self.combo_label_2):
            le = ed_cb.lineEdit()
            if le:
                le.setStyleSheet("background-color: transparent; color: #0f172a; padding: 0px 4px; border: none;")

        # KẾT NỐI SIGNALS
        self.spin_dpi.valueChanged.connect(self._on_dpi_spin_changed)
        self.spin_mm_per_px.valueChanged.connect(self._on_mm_per_px_changed)
        self.combo_display_unit.currentIndexChanged.connect(self._on_display_unit_changed)
        self._update_dpi_preset_styles(96)

        self.visual_canvas.hotspot_clicked.connect(self.on_canvas_hotspot_clicked)
        self.visual_canvas.box_geometry_changed.connect(self.on_box_geometry_changed)
        self.combo_label_1.currentTextChanged.connect(self.on_label_changed)
        self.combo_label_2.currentTextChanged.connect(self.on_label_changed)
        self.combo_instance_scope.currentIndexChanged.connect(self.on_scope_changed)
        self.combo_param_1.currentIndexChanged.connect(self.on_form_param_changed)
        self.combo_param_2.currentIndexChanged.connect(self.on_form_param_changed)
        self.combo_operator.currentIndexChanged.connect(self.on_operator_changed)
        self.combo_true_result.currentIndexChanged.connect(self.on_form_param_changed)
        self.combo_target_type.currentIndexChanged.connect(self.on_target_type_changed)
        self.combo_math_op.currentIndexChanged.connect(self.on_form_param_changed)
        self.line_math_val.textChanged.connect(self.on_form_param_changed)
        
        self.btn_add_rule.clicked.connect(self.add_rule_to_table)
        self.btn_update_rule.clicked.connect(self.update_current_rule)
        self.btn_delete_rule.clicked.connect(self.delete_selected_rule)
        
        self.table_rules.cellClicked.connect(self.on_rule_row_clicked)
        self.table_rules.itemSelectionChanged.connect(self.on_rule_selection_changed)

    def _update_dpi_preset_styles(self, active_dpi: int):
        """Tô nổi bật nút preset DPI đang chọn (nền đen chữ trắng giống mẫu QUICK CONVERT)."""
        for dv, btn in self._dpi_preset_buttons.items():
            if dv == active_dpi:
                btn.setStyleSheet(
                    "QPushButton { background-color: #0f172a; color: #ffffff; border: 1.5px solid #0f172a; "
                    "border-radius: 4px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; "
                    "border-radius: 4px; font-weight: 600; } "
                    "QPushButton:hover { background-color: #f1f5f9; border-color: #94a3b8; }"
                )

    def _on_dpi_preset_clicked(self, dpi_val: int):
        """Chọn nhanh DPI từ dải [72, 96, 150, 300, 600] và tính tự động 1 px = 25.4 / DPI mm."""
        self.spin_dpi.setValue(int(dpi_val))

    def _on_dpi_spin_changed(self, dpi_val: int):
        if self._updating_unit:
            return
        self._updating_unit = True
        try:
            k_mm = round(25.4 / float(max(1, dpi_val)), 7)
            self.spin_mm_per_px.setValue(k_mm)
            self._current_mm_per_px = k_mm
            self._update_dpi_preset_styles(dpi_val)
        finally:
            self._updating_unit = False
        self._sync_unit_display(unit_toggled=False)

    def _on_mm_per_px_changed(self, val: float):
        if self._updating_unit:
            return
        self._updating_unit = True
        try:
            k_mm = float(val) if val > 0 else 0.2645833
            self._current_mm_per_px = k_mm
            # Kiểm tra xem có trùng mốc DPI preset nào không để highlight tương ứng
            matched_dpi = -1
            for dv in (72, 96, 150, 300, 600):
                if abs(k_mm - (25.4 / float(dv))) < 1e-5:
                    matched_dpi = dv
                    break
            self._update_dpi_preset_styles(matched_dpi)
        finally:
            self._updating_unit = False
        self._sync_unit_display(unit_toggled=False)

    def _on_display_unit_changed(self, _idx: int):
        if self._updating_unit:
            return
        self._sync_unit_display(unit_toggled=True)

    def _is_linear_math_value(self, op: str = None, target_type: str = None, math_op: str = None) -> bool:
        """Trả về True nếu ô line_math_val là đại lượng độ dài/tọa độ (px/mm), False nếu là hệ số nhân/chia vô hướng."""
        op_u = str(op if op is not None else (self.combo_operator.currentData() or '<')).upper()
        tt_u = str(target_type if target_type is not None else (self.combo_target_type.currentData() or 'LABEL')).upper()
        mo_u = str(math_op if math_op is not None else (self.combo_math_op.currentData() or 'NONE')).upper()
        if op_u.startswith('DIST_') or op_u in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
            return True
        if tt_u == 'CONSTANT':
            return True
        if mo_u in ('*', '/'):
            return False
        return True

    def _fmt_num_clean(self, v: float, max_dec: int = 4) -> str:
        s = f"{float(v):.{max_dec}f}".rstrip('0').rstrip('.')
        return s if s and s != '-0' else '0'

    def _px_to_display_str(self, px_str: str, is_linear: bool = True) -> str:
        unit = str(self.combo_display_unit.currentData() or 'px').lower()
        if unit != 'mm' or not is_linear:
            return str(px_str)
        try:
            k = float(self.spin_mm_per_px.value())
            v_mm = float(px_str) * (k if k > 0 else 0.2645833)
            return self._fmt_num_clean(v_mm, max_dec=4)
        except Exception:
            return str(px_str)

    def _display_str_to_px_str(self, disp_str: str, is_linear: bool = True) -> str:
        unit = str(self.combo_display_unit.currentData() or 'px').lower()
        if unit != 'mm' or not is_linear:
            return str(disp_str)
        try:
            k = float(self.spin_mm_per_px.value())
            v_px = float(disp_str) / (k if k > 0 else 0.2645833)
            return self._fmt_num_clean(v_px, max_dec=4)
        except Exception:
            return str(disp_str)

    def _update_math_val_unit_label(self):
        op = str(self.combo_operator.currentData() or '<').upper()
        is_lin = self._is_linear_math_value()
        u_tag = "mm" if (str(self.combo_display_unit.currentData() or 'px').lower() == 'mm' and is_lin) else ("px" if is_lin else "hệ số")
        if op in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
            self.lbl_math_val.setText(f"Dung sai ({u_tag}):")
        elif op.startswith('DIST_'):
            self.lbl_math_val.setText(f"Ngưỡng ({u_tag}):")
        else:
            self.lbl_math_val.setText(f"± ({u_tag}):")

    def _sync_unit_display(self, unit_toggled: bool = False):
        """Đồng bộ hiển thị đơn vị (px ⇄ mm) trên Canvas, ô nhập ngưỡng và bảng Rules mà vẫn giữ Pixel làm gốc."""
        old_unit = self._current_display_unit
        new_unit = str(self.combo_display_unit.currentData() or 'px').lower()
        k_mm = float(self.spin_mm_per_px.value())
        if k_mm <= 0:
            k_mm = 0.2645833

        # Nếu có rule đang chọn, lấy giá trị px gốc chuẩn từ rule; nếu đang gõ dở thì quy đổi theo old_unit
        is_lin = self._is_linear_math_value()
        if unit_toggled and old_unit != new_unit and is_lin:
            raw_txt = self.line_math_val.text().strip() or '0'
            try:
                raw_v = float(raw_txt)
                px_v = (raw_v / k_mm) if old_unit == 'mm' else raw_v
                new_disp = self._fmt_num_clean(px_v * k_mm, 4) if new_unit == 'mm' else self._fmt_num_clean(px_v, 4)
                prev_pop = self._is_populating
                self._is_populating = True
                try:
                    self.line_math_val.setText(new_disp)
                finally:
                    self._is_populating = prev_pop
            except Exception:
                pass
        elif (not unit_toggled) and new_unit == 'mm' and is_lin:
            # Người dùng đổi hệ số mm/px trong khi đang hiển thị mm -> tính lại hiển thị mm từ px gốc của rule đang chọn
            if self.editing_rule_index is not None and 0 <= self.editing_rule_index < len(self.rules_list):
                px_src = str(self.rules_list[self.editing_rule_index].get('math_operand_val', '0'))
                prev_pop = self._is_populating
                self._is_populating = True
                try:
                    self.line_math_val.setText(self._px_to_display_str(px_src, is_linear=True))
                finally:
                    self._is_populating = prev_pop

        self._current_display_unit = new_unit
        self._current_mm_per_px = k_mm
        self._update_math_val_unit_label()
        self.visual_canvas.set_unit_config(new_unit, k_mm)
        if not self._is_populating:
            self.on_form_param_changed()
            self.refresh_rules_table()

    def on_reset_canvas_clicked(self):
        """Khôi phục vị trí mặc định của 2 box và cuộn thanh cuộn canvas về gốc tọa độ (0, 0)."""
        self.visual_canvas.reset_positions()
        if hasattr(self, 'canvas_scroll'):
            self.canvas_scroll.horizontalScrollBar().setValue(0)
            self.canvas_scroll.verticalScrollBar().setValue(0)

    def on_box_geometry_changed(self, box_idx: int, x: float, y: float, w: float, h: float):
        """Cập nhật tọa độ 2 box thời gian thực vào Rule đang được chỉnh sửa để không bao giờ bị mất."""
        if self._is_populating:
            return
        if self.editing_rule_index is not None and 0 <= self.editing_rule_index < len(self.rules_list):
            rule = self.rules_list[self.editing_rule_index]
            key = 'box1_rect' if box_idx == 1 else 'box2_rect'
            rule[key] = f"{x:.1f},{y:.1f},{w:.1f},{h:.1f}"

    def showEvent(self, event):
        super().showEvent(event)
        if not hasattr(self, '_initial_canvas_positioned'):
            self._initial_canvas_positioned = True
            if self.rules_list:
                # Nạp lại chính xác Rule đang chọn sau khi toàn bộ Layout và Canvas đã ổn định kích thước
                cur_idx = self.editing_rule_index if self.editing_rule_index is not None else 0
                QtCore.QTimer.singleShot(80, lambda: self.load_rule_into_editor(cur_idx))
            else:
                QtCore.QTimer.singleShot(80, self.visual_canvas.reset_positions)

    def _update_scope_hint(self, scope: str):
        """Hiển thị mô tả trực quan và ý nghĩa của Scope."""
        if scope == 'ALL_A_IN_ONE_B':
            self.lbl_scope_hint.setText(
                "💡 <b>Mô hình N vs 1:</b> Kiểm tra tập hợp đối tượng A nằm trong khay/vùng chứa B. Bất kỳ đối tượng A nào vượt ra ngoài biên giới hạn (hoặc vi phạm điều kiện) sẽ ngay lập tức phán định toàn bộ Task là <b>NG</b>!"
            )
        elif scope == 'ONE_A_IN_ANY_B':
            self.lbl_scope_hint.setText(
                "💡 <b>Mô hình 1 vs N:</b> Kiểm tra 1 đối tượng A với tập hợp nhiều vùng giới hạn / vùng cấm B. Nếu đối tượng A đi vào bất kỳ vùng B nào sẽ lập tức phán định <b>NG</b>!"
            )
        elif scope == 'ALL_A_VS_ALL_B':
            self.lbl_scope_hint.setText(
                "💡 <b>Mô hình N vs N:</b> Kiểm tra toàn diện mọi cặp đối tượng giữa tập hợp nhãn A và tập hợp nhãn B. Chỉ cần 1 cặp vi phạm sẽ phán định <b>NG</b>."
            )
        else:
            self.lbl_scope_hint.setText(
                "💡 <b>Mô hình 1 vs 1:</b> So sánh trực tiếp giữa 1 đối tượng nhãn A với 1 đối tượng nhãn B (hoặc hằng số cố định)."
            )

    def on_scope_changed(self):
        if self._is_populating:
            return
        scope = self.combo_instance_scope.currentData() or '1_VS_1'
        self._update_scope_hint(scope)
        self.visual_canvas.set_instance_scope(scope)
        
        if scope in ('ALL_A_IN_ONE_B', 'ONE_A_IN_ANY_B'):
            cur_op = self.combo_operator.currentData()
            if cur_op not in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
                idx_inside = self.combo_operator.findData('INSIDE')
                if idx_inside >= 0:
                    self.combo_operator.setCurrentIndex(idx_inside)
        self.on_form_param_changed()

    def on_operator_changed(self):
        if self._is_populating:
            return
        op = self.combo_operator.currentData() or '<'
        is_spatial = op in ('INSIDE', 'OUTSIDE', 'OVERLAP')
        is_distance = op.startswith('DIST_')

        if is_spatial:
            idx_p1 = self.combo_param_1.findData('FULL_BOX')
            if idx_p1 >= 0:
                self.combo_param_1.setCurrentIndex(idx_p1)
            self.combo_param_1.setEnabled(False)

            idx_lbl = self.combo_target_type.findData('LABEL')
            if idx_lbl >= 0:
                self.combo_target_type.setCurrentIndex(idx_lbl)
            self.combo_target_type.setEnabled(False)

            idx_p2 = self.combo_param_2.findData('FULL_BOX')
            if idx_p2 >= 0:
                self.combo_param_2.setCurrentIndex(idx_p2)
            self.combo_param_2.setEnabled(False)
            self.combo_label_2.setEnabled(True)

            self.lbl_math_op.setText("Bù Margin:")
            self.lbl_math_val.setText("Dung sai (px):")
            self.line_math_val.setPlaceholderText("VD: 5 hoặc -5")
            self.combo_math_op.setEnabled(True)
            self.line_math_val.setEnabled(True)

        elif is_distance:
            self.combo_param_1.setEnabled(True)
            # Khóa so sánh với Nhãn B (chọn cạnh của B)
            idx_lbl = self.combo_target_type.findData('LABEL')
            if idx_lbl >= 0:
                self.combo_target_type.setCurrentIndex(idx_lbl)
            self.combo_target_type.setEnabled(False)
            self.combo_label_2.setEnabled(True)
            self.combo_param_2.setEnabled(True)

            # Nếu đang chọn FULL_BOX thì tự đổi sang Y_MAX và Y_MIN mặc định
            if self.combo_param_1.currentData() == 'FULL_BOX':
                idx_ymax = self.combo_param_1.findData('Y_MAX')
                if idx_ymax >= 0:
                    self.combo_param_1.setCurrentIndex(idx_ymax)
            if self.combo_param_2.currentData() == 'FULL_BOX':
                idx_ymin = self.combo_param_2.findData('Y_MIN')
                if idx_ymin >= 0:
                    self.combo_param_2.setCurrentIndex(idx_ymin)

            self.lbl_math_op.setText("Phép tính:")
            idx_none = self.combo_math_op.findData('NONE')
            if idx_none >= 0:
                self.combo_math_op.setCurrentIndex(idx_none)
            self.combo_math_op.setEnabled(False)

            self.lbl_math_val.setText("Ngưỡng (px):")
            self.line_math_val.setPlaceholderText("VD: 40 hoặc 25.5")
            self.line_math_val.setEnabled(True)

        else:
            self.combo_param_1.setEnabled(True)
            self.combo_target_type.setEnabled(True)
            is_label = (self.combo_target_type.currentData() == 'LABEL')
            self.combo_label_2.setEnabled(is_label)
            self.combo_param_2.setEnabled(is_label)

            self.lbl_math_op.setText("Bù trừ:")
            self.combo_math_op.setEnabled(True)
            self.lbl_math_val.setText("± (px):")
            self.line_math_val.setPlaceholderText("VD: 15.5 hoặc dung sai viền")
            self.line_math_val.setEnabled(True)

        self._update_math_val_unit_label()
        self.on_form_param_changed()

    def populate_data(self):
        """Đổ toàn bộ dữ liệu từ Database vào Form và Canvas chuẩn xác."""
        self._is_populating = True
        try:
            # Đảm bảo available_labels phản ánh đúng nhãn của model_id hiện tại
            if self.cursor and self.camera_id and self.model_id is not None:
                try:
                    from module_3.task_calculator_db import get_available_labels_for_camera
                    m_labels = get_available_labels_for_camera(self.cursor, self.camera_id, self.model_id)
                    if m_labels is not None:
                        self.available_labels = m_labels
                except Exception:
                    pass

            all_labels = set(self.available_labels)
            if self.preselected_labels:
                all_labels.update(self.preselected_labels)
            for r in self.rules_list:
                if r.get('label_1'):
                    all_labels.add(r['label_1'])
                if r.get('label_2'):
                    all_labels.add(r['label_2'])

            labels_list = sorted(list(all_labels))
            
            self.combo_label_1.clear()
            self.combo_label_2.clear()
            self.combo_label_1.addItems(labels_list)
            self.combo_label_2.addItems(labels_list)

            if self.task_data:
                self.line_task_name.setText(self.task_data.get('task_name', ''))
                task_type = self.task_data.get('task_type', 'RELATION_COORDINATE')
                idx = self.combo_task_type.findData(task_type)
                if idx < 0 and task_type == 'DISTANCE_CALC':
                    idx = self.combo_task_type.findData('DISTANCE')
                if idx >= 0:
                    self.combo_task_type.setCurrentIndex(idx)
                
                logic_mode = self.task_data.get('logic_mode', 'ALL_PASS')
                idx_logic = self.combo_logic.findData(logic_mode)
                if idx_logic >= 0:
                    self.combo_logic.setCurrentIndex(idx_logic)

                self.chk_task_enabled.setChecked(bool(self.task_data.get('enabled', True)))
                self.chk_show_overlay_text.setChecked(bool(self.task_data.get('show_overlay_text', True)))
                if hasattr(self, 'shot_scope_widget'):
                    self.shot_scope_widget.set_apply_shots(self.task_data.get('apply_shots', ''))
                self.line_plc_register.setText(self.task_data.get('assign_register', ''))
                val_state = self.task_data.get('value_state', self.task_data.get('Value_State', 1))
                self.spin_plc_state.setValue(int(val_state if val_state is not None else 1))
                self.spin_plc_on.setValue(int(self.task_data.get('value_bit_on', self.task_data.get('value_ok', self.task_data.get('Value_OK', 1)))))
                self.spin_plc_off.setValue(int(self.task_data.get('value_bit_off', self.task_data.get('value_ng', self.task_data.get('Value_NG', 0)))))

                # Nạp 3 thông số quy đổi đơn vị (mm_per_pixel, dpi, display_unit) từ DB
                self._updating_unit = True
                try:
                    k_mm = float(self.task_data.get('mm_per_pixel', 0.2645833) or 0.2645833)
                    if k_mm <= 0:
                        k_mm = 0.2645833
                    dpi_v = int(self.task_data.get('dpi', 96) or 96)
                    if dpi_v <= 0:
                        dpi_v = 96
                    disp_u = str(self.task_data.get('display_unit') or 'px').strip().lower()
                    if disp_u not in ('px', 'mm'):
                        disp_u = 'px'
                    self.spin_dpi.setValue(dpi_v)
                    self.spin_mm_per_px.setValue(k_mm)
                    idx_u = self.combo_display_unit.findData(disp_u)
                    self.combo_display_unit.setCurrentIndex(idx_u if idx_u >= 0 else 0)
                    self._current_display_unit = disp_u
                    self._current_mm_per_px = k_mm
                    matched_dpi = -1
                    for dv in (72, 96, 150, 300, 600):
                        if abs(k_mm - (25.4 / float(dv))) < 1e-5:
                            matched_dpi = dv
                            break
                    self._update_dpi_preset_styles(matched_dpi)
                    self.visual_canvas.set_unit_config(disp_u, k_mm)
                finally:
                    self._updating_unit = False

            self._update_math_val_unit_label()
            self.refresh_rules_table()

            if self.rules_list:
                self.load_rule_into_editor(0)
                self.table_rules.selectRow(0)
            else:
                if len(self.preselected_labels) >= 2:
                    self.combo_label_1.setCurrentText(self.preselected_labels[0])
                    self.combo_label_2.setCurrentText(self.preselected_labels[1])
                elif len(self.preselected_labels) == 1:
                    self.combo_label_1.setCurrentText(self.preselected_labels[0])
                self._update_scope_hint('1_VS_1')
                self.on_label_changed()
                self.on_form_param_changed()
        finally:
            self._is_populating = False

    def load_rule_into_editor(self, rule_idx: int):
        """Nạp chính xác thông số của 1 Rule vào Builder và Canvas đồ họa."""
        if not (0 <= rule_idx < len(self.rules_list)):
            return

        self._is_populating = True
        try:
            rule = self.rules_list[rule_idx]
            self.editing_rule_index = rule_idx

            # 0. Chế độ đối tượng (Scope)
            scope = rule.get('instance_scope', '1_VS_1')
            idx_scope = self.combo_instance_scope.findData(scope)
            if idx_scope >= 0:
                self.combo_instance_scope.setCurrentIndex(idx_scope)
            self._update_scope_hint(scope)
            self.visual_canvas.set_instance_scope(scope, reset=False)

            # 1. Nhãn 1 & Nhãn 2
            lbl1 = rule.get('label_1', '')
            lbl2 = rule.get('label_2', '')
            if lbl1:
                idx1 = self.combo_label_1.findText(lbl1)
                if idx1 >= 0:
                    self.combo_label_1.setCurrentIndex(idx1)
                else:
                    self.combo_label_1.addItem(lbl1)
                    self.combo_label_1.setCurrentText(lbl1)
            
            if lbl2:
                idx2 = self.combo_label_2.findText(lbl2)
                if idx2 >= 0:
                    self.combo_label_2.setCurrentIndex(idx2)
                else:
                    self.combo_label_2.addItem(lbl2)
                    self.combo_label_2.setCurrentText(lbl2)

            # 2. Toán tử Operator
            op = rule.get('operator', '<')
            idx_op = self.combo_operator.findData(op)
            if idx_op >= 0:
                self.combo_operator.setCurrentIndex(idx_op)

            # 3. Target Type
            tt = rule.get('target_type', 'LABEL')
            idx_tt = self.combo_target_type.findData(tt)
            if idx_tt >= 0:
                self.combo_target_type.setCurrentIndex(idx_tt)

            # 4. Vế trái LHS (Param 1) & Vế phải RHS (Param 2)
            p1 = rule.get('param_1', 'X_MIN')
            idx_p1 = self.combo_param_1.findData(p1)
            if idx_p1 >= 0:
                self.combo_param_1.setCurrentIndex(idx_p1)

            p2 = rule.get('param_2', 'X_MIN')
            idx_p2 = self.combo_param_2.findData(p2)
            if idx_p2 >= 0:
                self.combo_param_2.setCurrentIndex(idx_p2)

            is_spatial = op in ('INSIDE', 'OUTSIDE', 'OVERLAP')
            is_distance = op.startswith('DIST_')
            if is_spatial:
                self.combo_param_1.setEnabled(False)
                self.combo_param_2.setEnabled(False)
                self.combo_target_type.setEnabled(False)
                self.lbl_math_op.setText("Bù Margin:")
                self.lbl_math_val.setText("Dung sai (px):")
                self.combo_math_op.setEnabled(True)
            elif is_distance:
                self.combo_param_1.setEnabled(True)
                self.combo_param_2.setEnabled(True)
                self.combo_target_type.setEnabled(False)
                self.lbl_math_op.setText("Phép tính:")
                self.combo_math_op.setEnabled(False)
                self.lbl_math_val.setText("Ngưỡng (px):")
            else:
                self.combo_param_1.setEnabled(True)
                self.combo_target_type.setEnabled(True)
                self.combo_param_2.setEnabled(tt == 'LABEL')
                self.lbl_math_op.setText("Bù trừ:")
                self.combo_math_op.setEnabled(True)
                self.lbl_math_val.setText("± (px):")

            # 5. Math Op & Value (dữ liệu gốc trong rule luôn là px; hiển thị lên ô nhập theo display_unit)
            m_op = rule.get('math_op', 'NONE')
            idx_mop = self.combo_math_op.findData(m_op)
            if idx_mop >= 0:
                self.combo_math_op.setCurrentIndex(idx_mop)

            m_val_px = str(rule.get('math_operand_val', '0'))
            is_lin = self._is_linear_math_value(op=op, target_type=tt, math_op=m_op)
            self.line_math_val.setText(self._px_to_display_str(m_val_px, is_linear=is_lin))
            self._update_math_val_unit_label()

            # 6. Condition True Result
            c_res = rule.get('condition_true_result', 'NG')
            idx_cres = self.combo_true_result.findData(c_res)
            if idx_cres >= 0:
                self.combo_true_result.setCurrentIndex(idx_cres)

            # 7. Đồng bộ Canvas Đồ Họa trực quan (Canvas luôn nhận giá trị gốc px + cấu hình unit để hiển thị)
            self.visual_canvas.set_labels(lbl1, lbl2)
            self.visual_canvas.set_selected_param(1, p1)
            self.visual_canvas.set_selected_param(2, p2)
            self.visual_canvas.set_target_type(tt)
            self.visual_canvas.set_math_info(m_op, m_val_px)
            self.visual_canvas.set_operator_and_result(op, c_res)

            # 8. Phục hồi chính xác tọa độ và kích thước 2 Box theo Rule
            b1_val = rule.get('box1_rect')
            b2_val = rule.get('box2_rect')
            if b1_val and b2_val:
                try:
                    def _parse_rect(val):
                        if isinstance(val, (list, tuple)) and len(val) == 4:
                            return [float(v) for v in val]
                        s = str(val).replace('[', '').replace(']', '').replace('(', '').replace(')', '').strip()
                        parts = [float(v.strip()) for v in s.split(',') if v.strip()]
                        return parts if len(parts) == 4 else None

                    r1 = _parse_rect(b1_val)
                    r2 = _parse_rect(b2_val)
                    if r1 and r2:
                        self.visual_canvas.set_box_geometry(1, r1[0], r1[1], r1[2], r1[3])
                        self.visual_canvas.set_box_geometry(2, r2[0], r2[1], r2[2], r2[3])
                    else:
                        self.visual_canvas.reset_positions()
                except Exception:
                    self.visual_canvas.reset_positions()
            else:
                self.visual_canvas.reset_positions()

            self.btn_update_rule.setText(f"💾 Cập Nhật Rule #{rule_idx + 1}")
        finally:
            self._is_populating = False

    def on_rule_row_clicked(self, row: int, col: int):
        if not self._is_populating:
            self.load_rule_into_editor(row)

    def on_rule_selection_changed(self):
        if not self._is_populating:
            rows = self.table_rules.selectionModel().selectedRows()
            if rows:
                self.load_rule_into_editor(rows[0].row())

    def on_label_changed(self):
        if self._is_populating:
            return
        lbl1 = self.combo_label_1.currentText()
        lbl2 = self.combo_label_2.currentText()
        self.visual_canvas.set_labels(lbl1, lbl2)

    def on_form_param_changed(self):
        if self._is_populating:
            return
        p1 = self.combo_param_1.currentData() or 'X_MIN'
        p2 = self.combo_param_2.currentData() or 'X_MIN'
        op = self.combo_operator.currentData() or '<'
        res = self.combo_true_result.currentData() or 'NG'
        tt = self.combo_target_type.currentData() or 'LABEL'
        m_op = self.combo_math_op.currentData() or 'NONE'
        m_val_disp = self.line_math_val.text().strip() or '0'
        is_lin = self._is_linear_math_value(op=op, target_type=tt, math_op=m_op)
        m_val_px = self._display_str_to_px_str(m_val_disp, is_linear=is_lin)
        self._update_math_val_unit_label()

        self.visual_canvas.set_selected_param(1, p1)
        self.visual_canvas.set_selected_param(2, p2)
        self.visual_canvas.set_target_type(tt)
        self.visual_canvas.set_math_info(m_op, m_val_px)
        self.visual_canvas.set_operator_and_result(op, res)

    def on_canvas_hotspot_clicked(self, box_idx: int, param_name: str):
        if box_idx == 1:
            idx = self.combo_param_1.findData(param_name)
            if idx >= 0:
                self.combo_param_1.setCurrentIndex(idx)
        else:
            idx = self.combo_param_2.findData(param_name)
            if idx >= 0:
                self.combo_param_2.setCurrentIndex(idx)
        self.on_form_param_changed()

    def on_target_type_changed(self):
        is_label = (self.combo_target_type.currentData() == 'LABEL')
        self.combo_label_2.setEnabled(is_label)
        self.combo_param_2.setEnabled(is_label)
        self.on_form_param_changed()

    def _build_rule_dict_from_form(self) -> Optional[Dict[str, Any]]:
        """Thu thập dữ liệu từ Form thành Dictionary Rule chuẩn xác."""
        scope = self.combo_instance_scope.currentData() or '1_VS_1'
        lbl1 = self.combo_label_1.currentText().strip()
        lbl2 = self.combo_label_2.currentText().strip()
        target_type = self.combo_target_type.currentData()
        
        if not lbl1:
            QtWidgets.QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn hoặc nhập Nhãn 1 (Label A)!")
            return None
        if target_type == 'LABEL' and not lbl2:
            QtWidgets.QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn hoặc nhập Nhãn 2 (Label B)!")
            return None

        param1 = self.combo_param_1.currentData() or 'X_MIN'
        op = self.combo_operator.currentData() or '<'
        param2 = self.combo_param_2.currentData() if target_type == 'LABEL' else ''
        math_op = self.combo_math_op.currentData() or 'NONE'
        math_val_disp = self.line_math_val.text().strip() or '0'
        is_lin = self._is_linear_math_value(op=op, target_type=target_type, math_op=math_op)
        # Quy đổi về đơn vị gốc Pixel (px) để lưu trữ nhất quán trong Database
        math_val = self._display_str_to_px_str(math_val_disp, is_linear=is_lin)
        true_res = self.combo_true_result.currentData() or 'NG'

        if op in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
            param1 = 'FULL_BOX'
            param2 = 'FULL_BOX'

        try:
            val_f = float(math_val)
        except Exception:
            val_f = 0.0

        # Xây dựng mô tả rule chuyên nghiệp
        if op.startswith('DIST_X_'):
            comp_op = op.replace('DIST_X_', '')
            rule_desc = f"Khoảng cách ngang ΔX [{param1}({lbl1}) ➔ {param2}({lbl2})] {comp_op} {math_val}px ➔ {true_res}"
        elif op.startswith('DIST_Y_'):
            comp_op = op.replace('DIST_Y_', '')
            rule_desc = f"Khoảng cách dọc ΔY [{param1}({lbl1}) ➔ {param2}({lbl2})] {comp_op} {math_val}px ➔ {true_res}"
        elif op.startswith('DIST_'):
            comp_op = op.replace('DIST_', '')
            rule_desc = f"Khoảng cách đường thẳng [{param1}({lbl1}) ➔ {param2}({lbl2})] {comp_op} {math_val}px ➔ {true_res}"
        elif scope == 'ALL_A_IN_ONE_B':
            rule_desc = f"[N vs 1] Mọi {lbl1} {op} {lbl2} ➔ {true_res}"
        elif scope == 'ONE_A_IN_ANY_B':
            rule_desc = f"[1 vs N] {lbl1} {op} Bất kỳ {lbl2} ➔ {true_res}"
        elif scope == 'ALL_A_VS_ALL_B':
            rule_desc = f"[N vs N] Mọi {lbl1} {op} Mọi {lbl2} ➔ {true_res}"
        else:
            lhs_str = f"{param1}({lbl1})"
            rhs_str = f"{param2}({lbl2})" if target_type == 'LABEL' else f"CONSTANT({math_val})"
            if math_op != 'NONE':
                rhs_str += f" {math_op} {math_val}"
            rule_desc = f"{lhs_str} {op} {rhs_str} ➔ {true_res}"

        b1_geo = self.visual_canvas.get_box_geometry(1)
        b2_geo = self.visual_canvas.get_box_geometry(2)
        b1_str = f"{b1_geo[0]:.1f},{b1_geo[1]:.1f},{b1_geo[2]:.1f},{b1_geo[3]:.1f}"
        b2_str = f"{b2_geo[0]:.1f},{b2_geo[1]:.1f},{b2_geo[2]:.1f},{b2_geo[3]:.1f}"

        return {
            'label_1': lbl1,
            'param_1': param1,
            'instance_select_1': 'BEST_CONF',
            'instance_scope': scope,
            'operator': op,
            'target_type': target_type,
            'label_2': lbl2 if target_type == 'LABEL' else '',
            'param_2': param2,
            'instance_select_2': 'BEST_CONF',
            'math_op': math_op,
            'math_operand_type': 'CONSTANT',
            'math_operand_val': math_val,
            'min_value': val_f if op.startswith('DIST_') else 0.0,
            'max_value': 0.0,
            'condition_true_result': true_res,
            'enabled': True,
            'description': rule_desc,
            'box1_rect': b1_str,
            'box2_rect': b2_str
        }

    def add_rule_to_table(self):
        """Thêm 1 rule mới vào danh sách."""
        rule_obj = self._build_rule_dict_from_form()
        if not rule_obj:
            return

        self._is_populating = True
        try:
            self.rules_list.append(rule_obj)
            self.refresh_rules_table()
            new_row = len(self.rules_list) - 1
            self.table_rules.selectRow(new_row)
        finally:
            self._is_populating = False
        self.load_rule_into_editor(new_row)

    def update_current_rule(self):
        """Cập nhật lại Rule đang chọn trên bảng."""
        if self.editing_rule_index is None or not (0 <= self.editing_rule_index < len(self.rules_list)):
            self.add_rule_to_table()
            return

        rule_obj = self._build_rule_dict_from_form()
        if not rule_obj:
            return

        old_id = self.rules_list[self.editing_rule_index].get('id')
        if old_id:
            rule_obj['id'] = old_id

        self._is_populating = True
        try:
            self.rules_list[self.editing_rule_index] = rule_obj
            self.refresh_rules_table()
            self.table_rules.selectRow(self.editing_rule_index)
        finally:
            self._is_populating = False
        self.load_rule_into_editor(self.editing_rule_index)

    def refresh_rules_table(self):
        """Làm mới toàn bộ bảng danh sách Rules gồm 6 cột thông tin chi tiết."""
        self.table_rules.setRowCount(len(self.rules_list))
        for row_idx, r in enumerate(self.rules_list):
            item_stt = QtWidgets.QTableWidgetItem(str(row_idx + 1))
            item_stt.setTextAlignment(Qt.AlignCenter)
            item_stt.setForeground(QColor("#475569"))
            self.table_rules.setItem(row_idx, 0, item_stt)

            scope = r.get('instance_scope', '1_VS_1')
            scope_name = "1 vs 1"
            scope_color = "#334155"
            if scope == 'ALL_A_IN_ONE_B':
                scope_name = "N vs 1 (Tập hợp A vs B)"
                scope_color = "#0284c7"
            elif scope == 'ONE_A_IN_ANY_B':
                scope_name = "1 vs N (1 A vs Các vùng B)"
                scope_color = "#d97706"
            elif scope == 'ALL_A_VS_ALL_B':
                scope_name = "N vs N (Tập hợp A vs B)"
                scope_color = "#7c3aed"
            item_scope = QtWidgets.QTableWidgetItem(scope_name)
            item_scope.setTextAlignment(Qt.AlignCenter)
            item_scope.setForeground(QColor(scope_color))
            self.table_rules.setItem(row_idx, 1, item_scope)

            rule_op = str(r.get('operator', ''))
            cur_u = str(self.combo_display_unit.currentData() or 'px').lower()
            u_sfx = "mm" if cur_u == 'mm' else "px"
            raw_px_str = str(r.get('math_operand_val') if r.get('math_operand_val') not in (None, '') else r.get('min_value', 0))
            is_lin_r = self._is_linear_math_value(op=rule_op, target_type=r.get('target_type', 'LABEL'), math_op=r.get('math_op', 'NONE'))
            disp_val_str = self._px_to_display_str(raw_px_str, is_linear=is_lin_r)

            # Hiển thị cột Biểu thức động theo đơn vị đang chọn (px hoặc mm)
            if rule_op.startswith('DIST_X_'):
                comp_op = rule_op.replace('DIST_X_', '')
                desc = f"Khoảng cách ngang ΔX [{r.get('param_1', '')}({r.get('label_1', '')}) ➔ {r.get('param_2', '')}({r.get('label_2', '')})] {comp_op} {disp_val_str}{u_sfx} ➔ {r.get('condition_true_result', 'NG')}"
            elif rule_op.startswith('DIST_Y_'):
                comp_op = rule_op.replace('DIST_Y_', '')
                desc = f"Khoảng cách dọc ΔY [{r.get('param_1', '')}({r.get('label_1', '')}) ➔ {r.get('param_2', '')}({r.get('label_2', '')})] {comp_op} {disp_val_str}{u_sfx} ➔ {r.get('condition_true_result', 'NG')}"
            elif rule_op.startswith('DIST_'):
                comp_op = rule_op.replace('DIST_', '')
                desc = f"Khoảng cách đường thẳng [{r.get('param_1', '')}({r.get('label_1', '')}) ➔ {r.get('param_2', '')}({r.get('label_2', '')})] {comp_op} {disp_val_str}{u_sfx} ➔ {r.get('condition_true_result', 'NG')}"
            elif cur_u == 'mm' and scope == '1_VS_1' and rule_op not in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
                lhs_s = f"{r.get('param_1', '')}({r.get('label_1', '')})"
                rhs_s = f"{r.get('param_2', '')}({r.get('label_2', '')})" if r.get('target_type', 'LABEL') == 'LABEL' else f"CONSTANT({disp_val_str}{u_sfx})"
                if r.get('math_op') and r.get('math_op') != 'NONE':
                    m_sfx = u_sfx if is_lin_r else ""
                    rhs_s += f" {r.get('math_op')} {disp_val_str}{m_sfx}"
                desc = f"{lhs_s} {rule_op} {rhs_s} ➔ {r.get('condition_true_result', 'NG')}"
            else:
                desc = r.get('description') or f"{r.get('param_1', '')}({r.get('label_1', '')}) {rule_op} {r.get('param_2', '')}({r.get('label_2', '')})"
            item_desc = QtWidgets.QTableWidgetItem(desc)
            item_desc.setForeground(QColor("#0f172a"))
            self.table_rules.setItem(row_idx, 2, item_desc)

            item_lhs = QtWidgets.QTableWidgetItem(f"{r.get('label_1', '')} [{r.get('param_1', '')}]")
            item_lhs.setForeground(QColor("#1e293b"))
            self.table_rules.setItem(row_idx, 3, item_lhs)

            if rule_op.startswith('DIST_X_'):
                comp_op = rule_op.replace('DIST_X_', '')
                rhs_info = f"Khoảng cách ngang ΔX {comp_op} {disp_val_str} {u_sfx} [{r.get('param_2', '')}]"
            elif rule_op.startswith('DIST_Y_'):
                comp_op = rule_op.replace('DIST_Y_', '')
                rhs_info = f"Khoảng cách dọc ΔY {comp_op} {disp_val_str} {u_sfx} [{r.get('param_2', '')}]"
            elif rule_op.startswith('DIST_'):
                comp_op = rule_op.replace('DIST_', '')
                rhs_info = f"Khoảng cách {comp_op} {disp_val_str} {u_sfx} [{r.get('param_2', '')}]"
            else:
                rhs_target = r.get('label_2', '') if r.get('target_type') == 'LABEL' else f"HẰNG SỐ ({disp_val_str} {u_sfx})"
                rhs_param_str = f"[{r.get('param_2', '')}]" if (r.get('target_type') == 'LABEL' and r.get('param_2') != 'FULL_BOX') else ''
                rhs_info = f"{rule_op} {rhs_target} {rhs_param_str}".strip()
                if r.get('math_op') and r.get('math_op') != 'NONE':
                    m_sfx = f" {u_sfx}" if is_lin_r else ""
                    rhs_info += f" {r.get('math_op')} {disp_val_str}{m_sfx}"
            item_rhs = QtWidgets.QTableWidgetItem(rhs_info)
            item_rhs.setForeground(QColor("#1e293b"))
            self.table_rules.setItem(row_idx, 4, item_rhs)

            item_res = QtWidgets.QTableWidgetItem(f"Vi phạm ➔ {r.get('condition_true_result', 'NG')}")
            item_res.setTextAlignment(Qt.AlignCenter)
            if r.get('condition_true_result') == 'NG':
                item_res.setForeground(QColor("#dc2626"))
            else:
                item_res.setForeground(QColor("#16a34a"))
            self.table_rules.setItem(row_idx, 5, item_res)

    def delete_selected_rule(self):
        row = self.table_rules.currentRow()
        if 0 <= row < len(self.rules_list):
            del self.rules_list[row]
            self.refresh_rules_table()
            if self.rules_list:
                next_row = min(row, len(self.rules_list) - 1)
                self.table_rules.selectRow(next_row)
                self.load_rule_into_editor(next_row)
            else:
                self.editing_rule_index = None
                self.btn_update_rule.setText("💾 Cập Nhật")

    def save_task(self):
        """Kiểm tra và lưu Task + Rules vào MySQL."""
        task_name = self.line_task_name.text().strip()
        if not task_name:
            QtWidgets.QMessageBox.warning(self, "Thiếu Tên Task", "Vui lòng nhập Tên Task!")
            self.line_task_name.setFocus()
            return

        if not self.rules_list:
            QtWidgets.QMessageBox.warning(self, "Chưa có Quy Tắc", "Vui lòng thêm ít nhất 1 Rule cho Task này trước khi lưu!")
            return

        apply_shots_val = ''
        if hasattr(self, 'shot_scope_widget'):
            ok_scope, apply_shots_val = self.shot_scope_widget.validate_and_get_apply_shots(parent=self)
            if not ok_scope:
                return

        task_data = {
            'id': self.task_data.get('id'),
            'camera_id': self.camera_id,
            'model_id': self.model_id or self.task_data.get('model_id', 1),
            'task_name': task_name,
            'task_type': self.combo_task_type.currentData(),
            'logic_mode': self.combo_logic.currentData(),
            'action_on_fail': self.task_data.get('action_on_fail', 'NG'),
            'enabled': self.chk_task_enabled.isChecked(),
            'assign_register': self.line_plc_register.text().strip(),
            'value_state': self.spin_plc_state.value(),
            'Value_State': self.spin_plc_state.value(),
            'value_bit_on': self.spin_plc_on.value(),
            'value_ok': self.spin_plc_on.value(),
            'Value_OK': self.spin_plc_on.value(),
            'value_bit_off': self.spin_plc_off.value(),
            'value_ng': self.spin_plc_off.value(),
            'Value_NG': self.spin_plc_off.value(),
            'mm_per_pixel': round(float(self.spin_mm_per_px.value()), 7),
            'dpi': int(self.spin_dpi.value()),
            'display_unit': str(self.combo_display_unit.currentData() or 'px').strip().lower(),
            'show_overlay_text': self.chk_show_overlay_text.isChecked(),
            'apply_shots': apply_shots_val,
        }

        # ─────────────────────────────────────────────────────────────
        # BẮT BUỘC NHẬP LÝ DO THAY ĐỔI THEO QUY CHUẨN AUDIT TRAIL
        # ─────────────────────────────────────────────────────────────
        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'
        context_str = f"Camera: {self.camera_id} | Model ID: {self.model_id} | Task: {task_name}"

        reason_dlg = ChangeReasonDialog(
            current_user=curr_user,
            current_role=curr_role,
            context_info=context_str,
            parent=self
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return

        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        from module_3.task_calculator_db import save_task_and_rules
        saved_id = save_task_and_rules(self.cursor, self.connection, task_data, self.rules_list)
        if saved_id:
            try:
                from module_3.handle_option_models import Process_Model
                from _source.v5.v5 import _normalize_key_model
                cam_num = str(self.camera_id).removeprefix("camera-").removeprefix("built-in-")
                mod_num = str(self.model_id).removeprefix("model-")
                key_model = (f"camera-{cam_num}", f"model-{mod_num}")
                norm_target = _normalize_key_model(key_model)
                if hasattr(Process_Model, 'dict_active_tasks') and isinstance(Process_Model.dict_active_tasks, dict):
                    for km, tlist in Process_Model.dict_active_tasks.items():
                        if _normalize_key_model(km) == norm_target and isinstance(tlist, list):
                            found = False
                            for mem_task in tlist:
                                if mem_task.get('id') == saved_id:
                                    mem_task.update(task_data)
                                    mem_task['rules'] = self.rules_list
                                    found = True
                                    break
                            if not found:
                                new_t = dict(task_data)
                                new_t['id'] = saved_id
                                new_t['rules'] = self.rules_list
                                tlist.append(new_t)
            except Exception:
                pass

            try:
                save_snapshot(
                    cursor=self.cursor,
                    connection=self.connection,
                    scope_category='TASK_RULES',
                    change_reason=change_reason,
                    changed_by=curr_user,
                    camera_id=str(self.camera_id),
                    model_id=self.model_id or 1,
                    user_role=curr_role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                pass
            QtWidgets.QMessageBox.information(self, "Thành công", f"Đã lưu thành công Task '{task_name}' (ID: {saved_id}) cùng {len(self.rules_list)} rules và ghi nhận lịch sử!")
            self.accept()
        else:
            QtWidgets.QMessageBox.critical(self, "Lỗi Lưu Database", "Không thể lưu Task vào cơ sở dữ liệu. Vui lòng kiểm tra lại kết nối MySQL!")
