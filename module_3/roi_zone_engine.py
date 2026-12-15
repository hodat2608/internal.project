"""
Module: roi_zone_engine.py
Mục đích: Real-time Evaluation Engine cho tác vụ "ROI Zone Inspector" (Khoanh vùng phát hiện ROI trực quan đa vùng).
Phạm vi: ĐỘC LẬP THEO TỪNG TAB MODEL (Phù hợp với từng góc chụp riêng biệt của mỗi Shot trên dây chuyền).

Tính năng nâng cao:
1. Đa vùng kiểm tra (Multi-Zone ROI) với 3 cơ chế chuyên dụng trong thị giác công nghiệp:
   - INSPECTION (🟢 Vùng kiểm tra lỗi): Bắt lỗi nếu xuất hiện nhãn chỉ định trong vùng.
   - EXCLUSION / MASK (🔴 Vùng che / Bỏ qua nhiễu): Triệt tiêu báo động giả ở các khu vực bóng lóa, phản xạ hoặc logo cố định.
   - PRESENCE (🔵 Vùng kiểm tra hiện diện): Bắt buộc phải có linh kiện/nhãn trong vùng (bắt lỗi thiếu ốc, thiếu linh kiện).
2. Lọc theo nhãn cụ thể hoặc tất cả các nhãn (ALL).
3. Đánh giá thời gian thực (Real-time), hỗ trợ hiển thị HUD và giao tiếp PLC (assign_register, value_ok/value_ng).
"""

import unicodedata
import cv2
import numpy as np
from typing import List, Dict, Any, Tuple, Optional
from app_logger.app_logger import get_logger

_log = get_logger('module_3.roi_zone_engine')


def _to_ascii_hud(text: Any) -> str:
    """Chuẩn hóa chuỗi sang ASCII an toàn cho OpenCV cv2.putText (tránh lỗi font ???)."""
    s = str(text or '')
    s = s.replace('đ', 'd').replace('Đ', 'D')
    normalized = unicodedata.normalize('NFKD', s)
    return normalized.encode('ascii', 'ignore').decode('ascii').strip()


def _is_bbox_matching_zone(
    bx1: float,
    by1: float,
    bx2: float,
    by2: float,
    rx1: float,
    ry1: float,
    rx2: float,
    ry2: float,
    position_mode: str = 'CENTER'
) -> bool:
    """
    Kiểm tra bounding box chuẩn hóa [bx1, by1, bx2, by2] có nằm trong vùng ROI [rx1, ry1, rx2, ry2]
    theo kiểu vị trí được cấu hình hay không:
    - 'CENTER': Tâm (Center X, Center Y) của nhãn nằm trong vùng ROI (mặc định).
    - 'EDGE': Bất kỳ cạnh nào trong 4 cạnh (Trái / Phải / Trên / Dưới) của nhãn nằm trong vùng ROI.
    - 'EDGE_LEFT': Cạnh trái (X_MIN) nằm trong vùng ROI.
    - 'EDGE_RIGHT': Cạnh phải (X_MAX) nằm trong vùng ROI.
    - 'EDGE_TOP': Cạnh trên (Y_MIN) nằm trong vùng ROI.
    - 'EDGE_BOTTOM': Cạnh dưới (Y_MAX) nằm trong vùng ROI.
    """
    bx1, bx2 = min(bx1, bx2), max(bx1, bx2)
    by1, by2 = min(by1, by2), max(by1, by2)
    rx1, rx2 = min(rx1, rx2), max(rx1, rx2)
    ry1, ry2 = min(ry1, ry2), max(ry1, ry2)

    mode = str(position_mode or 'CENTER').strip().upper()
    if mode == 'EDGE_LEFT':
        return (rx1 <= bx1 <= rx2) and (by1 <= ry2 and by2 >= ry1)
    if mode == 'EDGE_RIGHT':
        return (rx1 <= bx2 <= rx2) and (by1 <= ry2 and by2 >= ry1)
    if mode == 'EDGE_TOP':
        return (ry1 <= by1 <= ry2) and (bx1 <= rx2 and bx2 >= rx1)
    if mode == 'EDGE_BOTTOM':
        return (ry1 <= by2 <= ry2) and (bx1 <= rx2 and bx2 >= rx1)
    if mode == 'EDGE':
        return (
            ((rx1 <= bx1 <= rx2) and (by1 <= ry2 and by2 >= ry1)) or
            ((rx1 <= bx2 <= rx2) and (by1 <= ry2 and by2 >= ry1)) or
            ((ry1 <= by1 <= ry2) and (bx1 <= rx2 and bx2 >= rx1)) or
            ((ry1 <= by2 <= ry2) and (bx1 <= rx2 and bx2 >= rx1))
        )

    cx = (bx1 + bx2) / 2.0
    cy = (by1 + by2) / 2.0
    return (rx1 <= cx <= rx2) and (ry1 <= cy <= ry2)


_VALID_COUNT_OPERATORS = ('!=', '==', '>', '<', '>=', '<=')


def _evaluate_numeric_condition(val: float, operator: str, target: float) -> bool:
    """So sánh giá trị số thực/nguyên với ngưỡng theo 6 toán tử (>, >=, <, <=, ==, !=)."""
    op = str(operator or '>').strip()
    if op == '=':
        op = '=='
    if op == '>':
        return val > target
    if op == '>=':
        return val >= target
    if op == '<':
        return val < target
    if op == '<=':
        return val <= target
    if op == '==':
        return abs(val - target) <= 1e-6
    if op == '!=':
        return abs(val - target) > 1e-6
    return val > target


def _fmt_size_num(v: float) -> str:
    """Định dạng số kích thước pixel gọn gàng (bỏ .0 nếu là số nguyên)."""
    try:
        fv = float(v)
        return str(int(round(fv))) if abs(fv - round(fv)) <= 1e-6 else f"{fv:.1f}"
    except (ValueError, TypeError):
        return "0"


def _is_zone_size_filter_active(zone: Dict[str, Any]) -> bool:
    """Kiểm tra vùng INSPECTION có bật kiểm tra kích thước Width/Height hay không."""
    if not bool(zone.get('size_filter_enabled', False)):
        return False
    return bool(zone.get('width_enabled', True)) or bool(zone.get('height_enabled', True))


def _evaluate_box_size_condition(box_w: float, box_h: float, zone: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Đánh giá điều kiện kích thước (Width / Height theo pixel) của một bounding box trong vùng INSPECTION.
    Hỗ trợ bật/tắt độc lập Width, Height, chọn riêng toán tử (>, >=, <, <=, ==, !=) và kết hợp AND / OR.
    Trả về: (is_matched: bool, rule_desc: str)
    """
    w_en = bool(zone.get('width_enabled', True))
    h_en = bool(zone.get('height_enabled', True))
    w_op = str(zone.get('width_op') or '>').strip()
    h_op = str(zone.get('height_op') or '>').strip()
    if w_op == '=':
        w_op = '=='
    if h_op == '=':
        h_op = '=='
    if w_op not in _VALID_COUNT_OPERATORS:
        w_op = '>'
    if h_op not in _VALID_COUNT_OPERATORS:
        h_op = '>'
    try:
        w_val = float(zone.get('width_val', 0) or 0)
    except (ValueError, TypeError):
        w_val = 0.0
    try:
        h_val = float(zone.get('height_val', 0) or 0)
    except (ValueError, TypeError):
        h_val = 0.0
    logic = str(zone.get('size_logic') or 'AND').strip().upper()
    if logic not in ('AND', 'OR'):
        logic = 'AND'

    if w_en and h_en:
        w_hit = _evaluate_numeric_condition(box_w, w_op, w_val)
        h_hit = _evaluate_numeric_condition(box_h, h_op, h_val)
        matched = (w_hit and h_hit) if logic == 'AND' else (w_hit or h_hit)
        desc = f"W{w_op}{_fmt_size_num(w_val)} {logic} H{h_op}{_fmt_size_num(h_val)}"
        return matched, desc
    if w_en:
        matched = _evaluate_numeric_condition(box_w, w_op, w_val)
        return matched, f"W{w_op}{_fmt_size_num(w_val)}"
    if h_en:
        matched = _evaluate_numeric_condition(box_h, h_op, h_val)
        return matched, f"H{h_op}{_fmt_size_num(h_val)}"
    return True, ""


def _evaluate_count_condition(count: int, operator: str, target_count: int) -> bool:
    """
    Đánh giá biểu thức so sánh số lượng trong vùng PRESENCE.
    Trả về True nếu biểu thức so sánh ĐÚNG (kết quả OK hay NG phụ thuộc condition_true_result):
    - '!=' : count != target_count
    - '==' : count == target_count
    - '>'  : count >  target_count
    - '<'  : count <  target_count (mặc định tương thích ngược)
    - '>=' : count >= target_count
    - '<=' : count <= target_count
    """
    op = str(operator or '<').strip()
    if op == '!=':
        return count != target_count
    if op == '==':
        return count == target_count
    if op == '>':
        return count > target_count
    if op == '<':
        return count < target_count
    if op == '>=':
        return count >= target_count
    if op == '<=':
        return count <= target_count
    return count < target_count


def is_label_managed_by_roi_presence(label: str, tasks_for_model: List[Dict[str, Any]]) -> bool:
    """
    Kiểm tra xem một nhãn cụ thể có đang được quản lý phán định OK/NG riêng bởi vùng ROI
    (PRESENCE có toán tử đếm, hoặc INSPECTION có bật điều kiện kích thước Width/Height) hay không.
    Khi thỏa điều kiện này, bảng Parameters toàn ảnh sẽ nhường quyền phán định OK/NG nhãn đó
    cho ROI Zone để tránh xung đột (VD: nhãn NG 'bui_chi' kích thước nhỏ đạt OK trong ROI A
    sẽ không bị bảng Parameters báo NG oan).
    """
    lbl_lower = str(label or '').strip().lower()
    if not lbl_lower or not tasks_for_model:
        return False

    for t in tasks_for_model:
        if not t.get('enabled', True):
            continue
        if t.get('task_type') != 'ROI_ZONE_INSPECTION' and not t.get('roi_rule'):
            continue
        r_rule = t.get('roi_rule') or {}
        for z in (r_rule.get('zones') or []):
            if not bool(z.get('rule_enabled', True)):
                continue
            z_type = str(z.get('zone_type') or '').upper()
            tgt = str(z.get('target_label') or 'ALL').strip().lower()
            if tgt in ('all', '', 'tất cả'):
                continue
            if tgt != lbl_lower:
                continue
            if z_type == 'PRESENCE':
                # Áp dụng khi vùng có cấu hình toán tử / vai trò đối tượng rõ ràng (hoặc vai trò NG_LABEL)
                if (
                    'count_operator' in z
                    or 'target_role' in z
                    or str(z.get('target_role') or '').upper() == 'NG_LABEL'
                ):
                    return True
            elif z_type == 'INSPECTION' and _is_zone_size_filter_active(z):
                return True
    return False


def resolve_dynamic_zones(
    zones: List[Dict[str, Any]],
    detections: List[Dict[str, Any]],
    img_w: int,
    img_h: int
) -> List[Dict[str, Any]]:
    """
    Phân giải danh sách vùng ROI (Multi-Zone):
    - Với vùng cố định (follow_label_enabled=False): Giữ nguyên tọa độ rect.
    - Với vùng bám nhãn (follow_label_enabled=True):
      Tìm các detection có nhãn khớp với anchor_label.
      Với mỗi detection tìm thấy, tạo một vùng ROI động tương ứng:
      + 'CENTER': Tâm ROI trùng tâm của detection anchor, giữ nguyên chiều rộng/cao đã vẽ.
      + 'BBOX': ROI bao trọn toàn bộ khung Bounding Box của detection anchor.
      + 'OFFSET': Giữ nguyên kích thước ROI và khoảng cách tương đối (offset_dx, offset_dy)
        từ tâm detection anchor đến tâm ROI (hỗ trợ ROI vẽ lệch hoặc nằm hẳn ngoài nhãn anchor).
      Nếu không phát hiện thấy nhãn anchor nào:
      Đánh dấu matched_anchor=False để PRESENCE bắt lỗi thiếu anchor,
      còn INSPECTION/EXCLUSION không tạo vùng ảo gây kích hoạt sai.
    """
    resolved = []
    max_w = max(1.0, float(img_w))
    max_h = max(1.0, float(img_h))

    for z in zones:
        if not z.get('follow_label_enabled'):
            resolved.append(dict(z))
            continue

        anchor_lbl = str(z.get('anchor_label') or '').strip().lower()
        if not anchor_lbl:
            resolved.append(dict(z))
            continue

        follow_mode = str(z.get('follow_mode') or 'CENTER').upper()
        orig_rect = z.get('rect', [0, 0, 1, 1])
        if len(orig_rect) != 4:
            orig_rect = [0, 0, 1, 1]

        matching_anchors = []
        for d in detections:
            x1 = float(d.get('x1', d.get('xmin', 0)))
            y1 = float(d.get('y1', d.get('ymin', 0)))
            x2 = float(d.get('x2', d.get('xmax', 0)))
            y2 = float(d.get('y2', d.get('ymax', 0)))
            name = str(d.get('label') or d.get('name') or '').strip().lower()

            if name == anchor_lbl:
                matching_anchors.append((x1, y1, x2, y2))

        if not matching_anchors:
            unmatched_z = dict(z)
            unmatched_z['is_dynamic'] = True
            unmatched_z['matched_anchor'] = False
            unmatched_z['rect'] = [-1.0, -1.0, -1.0, -1.0]
            resolved.append(unmatched_z)
            continue

        zw = abs(orig_rect[2] - orig_rect[0])
        zh = abs(orig_rect[3] - orig_rect[1])

        for ax1, ay1, ax2, ay2 in matching_anchors:
            acx = ((ax1 + ax2) / 2.0) / max_w
            acy = ((ay1 + ay2) / 2.0) / max_h

            if follow_mode == 'BBOX':
                rx1 = min(ax1, ax2) / max_w
                ry1 = min(ay1, ay2) / max_h
                rx2 = max(ax1, ax2) / max_w
                ry2 = max(ay1, ay2) / max_h
            elif follow_mode == 'OFFSET':
                try:
                    offset_dx = float(z.get('offset_dx', 0.0) or 0.0)
                except (ValueError, TypeError):
                    offset_dx = 0.0
                try:
                    offset_dy = float(z.get('offset_dy', 0.0) or 0.0)
                except (ValueError, TypeError):
                    offset_dy = 0.0
                target_cx = acx + offset_dx
                target_cy = acy + offset_dy
                rx1 = max(0.0, min(1.0, target_cx - zw / 2.0))
                ry1 = max(0.0, min(1.0, target_cy - zh / 2.0))
                rx2 = max(0.0, min(1.0, target_cx + zw / 2.0))
                ry2 = max(0.0, min(1.0, target_cy + zh / 2.0))
            else:  # 'CENTER'
                rx1 = max(0.0, acx - zw / 2.0)
                ry1 = max(0.0, acy - zh / 2.0)
                rx2 = min(1.0, acx + zw / 2.0)
                ry2 = min(1.0, acy + zh / 2.0)

            dyn_z = dict(z)
            dyn_z['rect'] = [round(rx1, 4), round(ry1, 4), round(rx2, 4), round(ry2, 4)]
            dyn_z['anchor_center'] = [round(acx, 4), round(acy, 4)]
            dyn_z['is_dynamic'] = True
            dyn_z['matched_anchor'] = True
            resolved.append(dyn_z)

    return resolved


def apply_roi_spatial_filter(
    draw_candidates: List[Dict[str, Any]],
    tasks_for_model: List[Dict[str, Any]],
    img_w: int,
    img_h: int
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    Áp dụng bộ lọc không gian ROI (Spatial ROI Filter) lên toàn bộ các detection trước khi phán định nhãn:
    1. EXCLUSION (Vùng che / Bỏ qua nhiễu):
       - Bất kỳ detection nào rơi vào vùng EXCLUSION (khớp target_label hoặc 'ALL') sẽ bị loại bỏ (is_excluded=True).
       - Không tham gia tính số lượng (name_counts) trong bảng parameters, không kích hoạt lỗi NG.
       - Box hiển thị đổi sang màu Cam (Masked / Bỏ qua nhiễu), không bị tô màu đỏ NG.
    2. INSPECTION (Vùng kiểm tra bắt lỗi):
       - Nếu có vùng INSPECTION nhắm vào nhãn (hoặc 'ALL'), bất kỳ detection nào nằm NGOÀI tất cả các vùng INSPECTION
         sẽ được xem là nằm ngoài khu vực kiểm tra (is_outside_roi=True).
       - Không tham gia tính số lượng lỗi cho bảng parameters.
       - Box hiển thị đổi sang màu Xám (Ngoài vùng kiểm tra), không bị tô màu đỏ NG.
    3. PRESENCE (Vùng hiện diện):
       - Không loại bỏ detection mà để evaluate_roi_zone_tasks đánh giá xem có đủ số lượng tối thiểu trong vùng hay không.

    Hỗ trợ cả ROI cố định lẫn ROI bám theo nhãn định vị (Follow Label).

    Trả về:
    - draw_candidates: Danh sách candidates đã được gắn cờ ('is_excluded', 'is_outside_roi', 'color')
    - effective_names: Danh sách tên nhãn hợp lệ (chưa bị che, nằm trong vùng kiểm tra) dùng cho Counter(effective_names)
    """
    if not draw_candidates:
        return draw_candidates, []

    # Thu thập tất cả các task ROI đang kích hoạt (enabled=True)
    roi_tasks = [
        t for t in (tasks_for_model or [])
        if t.get('enabled', True) and (t.get('task_type') == 'ROI_ZONE_INSPECTION' or t.get('roi_rule'))
    ]

    if not roi_tasks:
        return draw_candidates, [d['label'] for d in draw_candidates]

    all_zones = []
    for t in roi_tasks:
        r_rule = t.get('roi_rule') or {}
        zones = r_rule.get('zones', [])
        all_zones.extend(zones)

    if not all_zones:
        return draw_candidates, [d['label'] for d in draw_candidates]

    # Phân giải các vùng động bám theo nhãn (Follow Label)
    resolved_zones = resolve_dynamic_zones(all_zones, draw_candidates, img_w, img_h)

    exclusion_inside_zones = [
        z for z in resolved_zones
        if bool(z.get('rule_enabled', True))
        and str(z.get('zone_type', '')).upper() == 'EXCLUSION'
        and str(z.get('exclusion_scope') or 'INSIDE').strip().upper() != 'OUTSIDE'
        and z.get('matched_anchor', True)
    ]
    exclusion_outside_zones = [
        z for z in resolved_zones
        if bool(z.get('rule_enabled', True))
        and str(z.get('zone_type', '')).upper() == 'EXCLUSION'
        and str(z.get('exclusion_scope') or 'INSIDE').strip().upper() == 'OUTSIDE'
        and z.get('matched_anchor', True)
    ]
    inspection_zones = [
        z for z in resolved_zones
        if bool(z.get('rule_enabled', True))
        and str(z.get('zone_type', '')).upper() == 'INSPECTION'
        and z.get('matched_anchor', True)
    ]

    effective_names = []
    max_w = max(1.0, float(img_w))
    max_h = max(1.0, float(img_h))

    for d in draw_candidates:
        x1 = float(d.get('x1', 0))
        y1 = float(d.get('y1', 0))
        x2 = float(d.get('x2', 0))
        y2 = float(d.get('y2', 0))
        label_name = str(d.get('label') or '').strip()
        label_lower = label_name.lower()

        bx1 = min(x1, x2) / max_w
        by1 = min(y1, y2) / max_h
        bx2 = max(x1, x2) / max_w
        by2 = max(y1, y2) / max_h
        cx = (bx1 + bx2) / 2.0
        cy = (by1 + by2) / 2.0

        # Bước 1a: Kiểm tra xem có rơi vào vùng EXCLUSION (INSIDE — bỏ qua bên trong ROI) hay không
        is_excluded = False
        for ez in exclusion_inside_zones:
            rect = ez.get('rect', [0, 0, 1, 1])
            if len(rect) == 4:
                rx1, ry1, rx2, ry2 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
                tgt = str(ez.get('target_label') or 'ALL').strip().lower()
                if (rx1 <= cx <= rx2) and (ry1 <= cy <= ry2):
                    if tgt in ('all', '', 'tất cả') or label_lower == tgt:
                        is_excluded = True
                        break

        if is_excluded:
            d['is_excluded'] = True
            d['color'] = (255, 140, 0)  # Màu Cam trong hệ RGB (Masked / Bỏ qua bên trong ROI)
            continue

        # Bước 1b: Kiểm tra EXCLUSION (OUTSIDE — bỏ qua mọi đối tượng nằm BÊN NGOÀI vùng ROI, giữ lại bên trong để đánh giá bình thường)
        matching_out_ez = [
            ez for ez in exclusion_outside_zones
            if str(ez.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', label_lower)
        ]
        if matching_out_ez:
            is_inside_any_keep_zone = False
            for ez in matching_out_ez:
                rect = ez.get('rect', [0, 0, 1, 1])
                if len(rect) == 4:
                    rx1, ry1, rx2, ry2 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
                    if (rx1 <= cx <= rx2) and (ry1 <= cy <= ry2):
                        is_inside_any_keep_zone = True
                        break
            if not is_inside_any_keep_zone:
                d['is_excluded'] = True
                d['is_outside_roi'] = True
                d['color'] = (140, 140, 140)  # Màu Xám trong hệ RGB (Bị bỏ qua do nằm ngoài vùng ROI)
                continue

        # Bước 2: Kiểm tra xem có bị ràng buộc bởi vùng INSPECTION hay không
        matching_iz = [
            iz for iz in inspection_zones
            if str(iz.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', label_lower)
        ]

        if matching_iz:
            is_in_inspection = False
            for iz in matching_iz:
                rect = iz.get('rect', [0, 0, 1, 1])
                if len(rect) == 4:
                    rx1, ry1, rx2, ry2 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
                    pos_mode = str(iz.get('position_mode') or 'CENTER').strip().upper()
                    if _is_bbox_matching_zone(bx1, by1, bx2, by2, rx1, ry1, rx2, ry2, pos_mode):
                        is_in_inspection = True
                        break

            if not is_in_inspection:
                # Nằm ngoài tất cả các vùng INSPECTION dành cho nhãn này -> Bỏ qua, không bắt lỗi
                d['is_outside_roi'] = True
                d['color'] = (140, 140, 140)  # Màu Xám trong hệ RGB (Ngoài vùng kiểm tra)
                continue

        # Detection hợp lệ tham gia đánh giá
        d['is_roi_active'] = True
        effective_names.append(label_name)

    return draw_candidates, effective_names


def _draw_dashed_line(
    img: np.ndarray,
    pt1: Tuple[int, int],
    pt2: Tuple[int, int],
    color: Tuple[int, int, int],
    thickness: int = 2,
    dash_length: int = 12,
    gap_length: int = 7
):
    """Vẽ một đường thẳng nét đứt (dashed line) khử răng cưa trên ảnh OpenCV."""
    x1, y1 = pt1
    x2, y2 = pt2
    dist = float(np.hypot(x2 - x1, y2 - y1))
    if dist <= 0:
        return

    dx = (x2 - x1) / dist
    dy = (y2 - y1) / dist
    period = dash_length + gap_length

    curr_d = 0.0
    while curr_d < dist:
        seg_start = curr_d
        seg_end = min(dist, curr_d + dash_length)
        sx = int(round(x1 + seg_start * dx))
        sy = int(round(y1 + seg_start * dy))
        ex = int(round(x1 + seg_end * dx))
        ey = int(round(y1 + seg_end * dy))
        cv2.line(img, (sx, sy), (ex, ey), color, thickness, cv2.LINE_AA)
        curr_d += period


def draw_dashed_rectangle(
    img: np.ndarray,
    pt1: Tuple[int, int],
    pt2: Tuple[int, int],
    color: Tuple[int, int, int],
    thickness: int = 2,
    dash_length: int = 12,
    gap_length: int = 7
):
    """Vẽ hình chữ nhật viền nét đứt (Dashed Rectangle) với độ dày tùy chỉnh trên ảnh OpenCV."""
    x1, y1 = pt1
    x2, y2 = pt2
    rx1, rx2 = min(x1, x2), max(x1, x2)
    ry1, ry2 = min(y1, y2), max(y1, y2)

    _draw_dashed_line(img, (rx1, ry1), (rx2, ry1), color, thickness, dash_length, gap_length)
    _draw_dashed_line(img, (rx2, ry1), (rx2, ry2), color, thickness, dash_length, gap_length)
    _draw_dashed_line(img, (rx2, ry2), (rx1, ry2), color, thickness, dash_length, gap_length)
    _draw_dashed_line(img, (rx1, ry2), (rx1, ry1), color, thickness, dash_length, gap_length)


def evaluate_roi_zone_tasks(
    image_rgb: np.ndarray,
    valid_detections: List[Dict[str, Any]],
    roi_tasks: List[Dict[str, Any]],
    key_model: tuple = None,
    draw_overlay: bool = True
) -> Tuple[np.ndarray, bool, List[Dict[str, Any]], List[Tuple[str, Any]]]:
    """
    Thực thi kiểm tra toàn bộ các task ROI Zone trong frame ảnh hiện tại của Model này.

    Tham số:
    - image_rgb: Ảnh đầu vào dạng numpy RGB
    - valid_detections: Danh sách các detection hợp lệ [ {xmin, ymin, xmax, ymax, name, confidence}, ... ]
    - roi_tasks: Danh sách các task loại ROI_ZONE_INSPECTION đã kích hoạt (enabled=True)
    - key_model: Tuple định danh (camera, model), ví dụ ('camera-1', 'model-1')
    - draw_overlay: Cờ vẽ các vùng ROI lên ảnh

    Trả về:
    - result_image: Ảnh sau khi vẽ overlay các vùng ROI
    - all_pass: True nếu tất cả các task ROI đều đạt, False nếu có task bị NG
    - task_results: Danh sách kết quả chi tiết từng task
    - plc_to_send: Danh sách các lệnh ghi PLC [(register, value), ...]
    """
    if not roi_tasks:
        return image_rgb, True, [], []

    img_h, img_w = image_rgb.shape[:2]
    all_pass = True
    task_results = []
    plc_to_send = []
    _ng_roi_registers = set()

    annotated_img = image_rgb.copy() if draw_overlay else image_rgb

    # Dynamic visual scale tỷ lệ thuận theo kích thước ảnh (chuẩn tham chiếu ~1600px, ảnh nhỏ tự thu gọn hài hòa)
    ref_dim = (float(img_w) + float(img_h)) / 2.0
    scale = max(0.25, min(2.5, ref_dim / 1280.0))
    border_thickness = max(1, int(round(scale * 2.2)))
    dash_len = max(5, int(round(12 * scale)))
    gap_len = max(3, int(round(7 * scale)))
    font_scale = max(0.28, min(1.30, 0.45 * scale))
    font_thick = 1 if font_scale < 0.62 else max(2, int(round(scale * 1.1)))
    tag_pad = max(2, int(round(4 * scale)))

    # =========================================================================
    # HIỆU ỨNG LÀM ĐEN MỜ / HIGHLIGHT VÙNG ROI KHI DETECT HIỂN THỊ LÊN UI
    # =========================================================================
    if draw_overlay:
        all_resolved_for_dim = []
        for t in roi_tasks:
            if not t.get('enabled', True):
                continue
            r_rule = t.get('roi_rule') or {}
            z_list = r_rule.get('zones', [])
            if z_list:
                all_resolved_for_dim.extend(resolve_dynamic_zones(z_list, valid_detections, img_w, img_h))

        if all_resolved_for_dim:
            # a. Thu thập các vùng cần giữ sáng rõ bên trong: INSPECTION, PRESENCE, HIGHLIGHT (rule_enabled=False), và EXCLUSION (OUTSIDE)
            bright_boxes = []
            for z in all_resolved_for_dim:
                rule_en = bool(z.get('rule_enabled', True))
                z_type = str(z.get('zone_type') or 'INSPECTION').upper()
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                is_keep_bright = (
                    (not rule_en)
                    or z_type in ('INSPECTION', 'PRESENCE')
                    or (z_type == 'EXCLUSION' and ex_scope == 'OUTSIDE')
                )
                if is_keep_bright and z.get('matched_anchor', True):
                    rect = z.get('rect', [0, 0, 1, 1])
                    if len(rect) == 4:
                        bx1 = max(0, min(img_w - 1, int(min(rect[0], rect[2]) * img_w)))
                        by1 = max(0, min(img_h - 1, int(min(rect[1], rect[3]) * img_h)))
                        bx2 = max(0, min(img_w, int(max(rect[0], rect[2]) * img_w)))
                        by2 = max(0, min(img_h, int(max(rect[1], rect[3]) * img_h)))
                        if bx2 > bx1 and by2 > by1:
                            bright_boxes.append((bx1, by1, bx2, by2))

            # Nếu có ít nhất 1 vùng cần giữ sáng -> Làm đen mờ toàn bộ bên ngoài (Spotlight Highlight)
            if bright_boxes:
                dimmed_img = cv2.convertScaleAbs(annotated_img, alpha=0.45, beta=0)
                for bx1, by1, bx2, by2 in bright_boxes:
                    dimmed_img[by1:by2, bx1:bx2] = image_rgb[by1:by2, bx1:bx2]
                annotated_img = dimmed_img

            # b. Với các vùng EXCLUSION (INSIDE - Vùng Che bên trong): Làm đen mờ BÊN TRONG vùng này
            for z in all_resolved_for_dim:
                if not bool(z.get('rule_enabled', True)):
                    continue
                z_type = str(z.get('zone_type') or '').upper()
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                if z_type == 'EXCLUSION' and ex_scope != 'OUTSIDE' and z.get('matched_anchor', True):
                    rect = z.get('rect', [0, 0, 1, 1])
                    if len(rect) == 4:
                        ex1 = max(0, min(img_w - 1, int(min(rect[0], rect[2]) * img_w)))
                        ey1 = max(0, min(img_h - 1, int(min(rect[1], rect[3]) * img_h)))
                        ex2 = max(0, min(img_w, int(max(rect[0], rect[2]) * img_w)))
                        ey2 = max(0, min(img_h, int(max(rect[1], rect[3]) * img_h)))
                        if ex2 > ex1 and ey2 > ey1:
                            annotated_img[ey1:ey2, ex1:ex2] = cv2.convertScaleAbs(
                                annotated_img[ey1:ey2, ex1:ex2], alpha=0.40, beta=0
                            )

    for t in roi_tasks:
        if not t.get('enabled', True):
            continue

        task_id = t.get('id') or 0
        task_name = t.get('task_name') or f"ROI-{task_id}"
        rule_data = t.get('roi_rule') or {}
        zones = rule_data.get('zones', [])

        if not zones:
            continue

        task_violations = []
        zone_statuses = []

        # Phân giải các vùng động bám theo nhãn (Follow Label)
        resolved_zones = resolve_dynamic_zones(zones, valid_detections, img_w, img_h)

        # Bước 1: Tiền xử lý tọa độ tâm & 4 cạnh của từng detection (chuẩn hóa 0.0 - 1.0)
        det_info_list = []
        for d in valid_detections:
            xmin = float(d.get('xmin', d.get('x1', 0)))
            ymin = float(d.get('ymin', d.get('y1', 0)))
            xmax = float(d.get('xmax', d.get('x2', 0)))
            ymax = float(d.get('ymax', d.get('y2', 0)))
            name = str(d.get('name') or d.get('label') or '').strip()
            bx1 = min(xmin, xmax) / max(1.0, img_w)
            by1 = min(ymin, ymax) / max(1.0, img_h)
            bx2 = max(xmin, xmax) / max(1.0, img_w)
            by2 = max(ymin, ymax) / max(1.0, img_h)
            cx = (bx1 + bx2) / 2.0
            cy = (by1 + by2) / 2.0
            det_info_list.append({
                'raw': d,
                'name': name,
                'bx1': bx1,
                'by1': by1,
                'bx2': bx2,
                'by2': by2,
                'cx': cx,
                'cy': cy,
                'box_w': abs(xmax - xmin),
                'box_h': abs(ymax - ymin),
                'is_excluded': False
            })

        # Bước 2: Áp dụng các vùng EXCLUSION (INSIDE & OUTSIDE) đang bật điều kiện trước tiên
        exclusion_inside_zones = [
            z for z in resolved_zones
            if bool(z.get('rule_enabled', True))
            and str(z.get('zone_type', '')).upper() == 'EXCLUSION'
            and str(z.get('exclusion_scope') or 'INSIDE').strip().upper() != 'OUTSIDE'
            and z.get('matched_anchor', True)
        ]
        for ez in exclusion_inside_zones:
            rect = ez.get('rect', [0, 0, 1, 1])
            if len(rect) != 4:
                continue
            ex1, ey1, ex2, ey2 = rect
            target_lbl = str(ez.get('target_label') or 'ALL').strip().lower()

            rx1, ry1, rx2, ry2 = min(ex1, ex2), min(ey1, ey2), max(ex1, ex2), max(ey1, ey2)
            for dinfo in det_info_list:
                if (rx1 <= dinfo['cx'] <= rx2) and (ry1 <= dinfo['cy'] <= ry2):
                    if target_lbl in ('all', '', 'tất cả') or dinfo['name'].lower() == target_lbl:
                        dinfo['is_excluded'] = True

        exclusion_outside_zones = [
            z for z in resolved_zones
            if bool(z.get('rule_enabled', True))
            and str(z.get('zone_type', '')).upper() == 'EXCLUSION'
            and str(z.get('exclusion_scope') or 'INSIDE').strip().upper() == 'OUTSIDE'
            and z.get('matched_anchor', True)
        ]
        if exclusion_outside_zones:
            for dinfo in det_info_list:
                if dinfo['is_excluded']:
                    continue
                d_lbl = dinfo['name'].lower()
                matching_out = [
                    ez for ez in exclusion_outside_zones
                    if str(ez.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', d_lbl)
                ]
                if matching_out:
                    in_any = False
                    for ez in matching_out:
                        rect = ez.get('rect', [0, 0, 1, 1])
                        if len(rect) == 4:
                            rx1, ry1, rx2, ry2 = min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])
                            if (rx1 <= dinfo['cx'] <= rx2) and (ry1 <= dinfo['cy'] <= ry2):
                                in_any = True
                                break
                    if not in_any:
                        dinfo['is_excluded'] = True

        # Bước 3: Đánh giá từng vùng ROI (HIGHLIGHT-only, INSPECTION, PRESENCE & EXCLUSION)
        for z in resolved_zones:
            z_id = z.get('id', '')
            z_name_raw = z.get('name') or f"Zone_{z_id}"
            z_name = _to_ascii_hud(z_name_raw) or f"Zone_{z_id}"
            rule_enabled = bool(z.get('rule_enabled', True))
            z_type = str(z.get('zone_type') or 'INSPECTION').upper() if rule_enabled else 'HIGHLIGHT'
            is_follow = bool(z.get('follow_label_enabled', False))
            anchor_lbl = str(z.get('anchor_label') or '')
            anchor_lbl_hud = _to_ascii_hud(anchor_lbl)
            matched_anchor = z.get('matched_anchor', True)

            cond_true_res = str(z.get('condition_true_result') or 'NG').strip().upper()
            if cond_true_res not in ('OK', 'NG'):
                cond_true_res = 'NG'

            # Xử lý trường hợp vùng bám nhãn nhưng không phát hiện thấy nhãn định vị anchor
            if is_follow and not matched_anchor:
                if rule_enabled and z_type == 'PRESENCE':
                    target_count_u = int(z.get('target_count', z.get('min_count', 1)))
                    count_op_u = str(z.get('count_operator') or '<').strip()
                    target_role_u = str(z.get('target_role') or 'OK_LABEL').strip().upper()
                    cond_hit_u = _evaluate_count_condition(0, count_op_u, target_count_u)
                    if cond_true_res == 'OK':
                        is_viol_u = not cond_hit_u
                    elif target_role_u == 'NG_LABEL':
                        is_viol_u = cond_hit_u
                    else:
                        is_viol_u = True
                    if is_viol_u:
                        violation_msg = f"{z_name}: Anchor '{anchor_lbl_hud}' not found for presence check"
                        task_violations.append(violation_msg)
                    zone_statuses.append({
                        'zone_name': z_name,
                        'zone_type': z_type,
                        'rule_enabled': rule_enabled,
                        'condition_true_result': cond_true_res,
                        'rect': [0, 0, 0, 0],
                        'target_label': str(z.get('target_label') or 'ALL'),
                        'target_count': target_count_u,
                        'count_operator': count_op_u,
                        'target_role': target_role_u,
                        'detected_count': 0,
                        'is_violated': is_viol_u
                    })
                elif rule_enabled and z_type == 'INSPECTION' and cond_true_res == 'OK':
                    target_role_u = str(z.get('target_role') or 'OK_LABEL').strip().upper()
                    size_on_u = _is_zone_size_filter_active(z)
                    if size_on_u and target_role_u == 'NG_LABEL':
                        # Nhãn lỗi (LABEL NG) có lọc kích thước: không tìm thấy anchor => không có lỗi trong vùng => OK
                        zone_statuses.append({
                            'zone_name': z_name,
                            'zone_type': z_type,
                            'rule_enabled': rule_enabled,
                            'condition_true_result': cond_true_res,
                            'target_role': target_role_u,
                            'size_filter_enabled': True,
                            'measured_sizes': '',
                            'rect': [0, 0, 0, 0],
                            'target_label': str(z.get('target_label') or 'ALL'),
                            'detected_count': 0,
                            'is_violated': False
                        })
                    else:
                        violation_msg = f"{z_name}: Anchor '{anchor_lbl_hud}' not found (required OK)"
                        task_violations.append(violation_msg)
                        zone_statuses.append({
                            'zone_name': z_name,
                            'zone_type': z_type,
                            'rule_enabled': rule_enabled,
                            'condition_true_result': cond_true_res,
                            'target_role': target_role_u,
                            'size_filter_enabled': size_on_u,
                            'rect': [0, 0, 0, 0],
                            'target_label': str(z.get('target_label') or 'ALL'),
                            'detected_count': 0,
                            'is_violated': True
                        })
                else:
                    # Với HIGHLIGHT / INSPECTION(NG) / EXCLUSION: Không có anchor -> Không kích hoạt vùng ảo / không báo NG
                    zone_statuses.append({
                        'zone_name': z_name,
                        'zone_type': z_type,
                        'rule_enabled': rule_enabled,
                        'condition_true_result': cond_true_res,
                        'rect': [0, 0, 0, 0],
                        'target_label': str(z.get('target_label') or 'ALL'),
                        'detected_count': 0,
                        'is_violated': False
                    })
                continue

            rect = z.get('rect', [0, 0, 1, 1])
            if len(rect) != 4:
                continue
            x1, y1, x2, y2 = rect
            target_lbl = str(z.get('target_label') or 'ALL').strip().lower()
            target_lbl_hud = _to_ascii_hud(z.get('target_label') or 'ALL') or 'ALL'
            target_count = int(z.get('target_count', z.get('min_count', 1 if z_type == 'PRESENCE' else 0)))
            count_op = str(z.get('count_operator') or '<').strip()
            if count_op not in _VALID_COUNT_OPERATORS:
                count_op = '<'
            target_role = str(z.get('target_role') or 'OK_LABEL').strip().upper()

            # Tìm các detection nằm trong vùng này (bỏ qua nếu chỉ ở chế độ HIGHLIGHT)
            pos_mode = str(z.get('position_mode') or 'CENTER').strip().upper() if z_type == 'INSPECTION' else 'CENTER'
            inside_dets = []
            if rule_enabled:
                rx1, ry1, rx2, ry2 = min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
                for dinfo in det_info_list:
                    if dinfo['is_excluded'] and z_type != 'EXCLUSION':
                        continue
                    if _is_bbox_matching_zone(
                        dinfo['bx1'], dinfo['by1'], dinfo['bx2'], dinfo['by2'],
                        rx1, ry1, rx2, ry2,
                        pos_mode
                    ):
                        if target_lbl in ('all', '', 'tất cả') or dinfo['name'].lower() == target_lbl:
                            inside_dets.append(dinfo)

            is_zone_violated = False
            violation_msg = ""
            size_filter_active = (z_type == 'INSPECTION') and _is_zone_size_filter_active(z)
            size_rule_desc = ""
            measured_sizes_summary = ""
            follow_desc = f" (Follow:{anchor_lbl_hud})" if is_follow and anchor_lbl_hud else ""
            pos_desc = f" [{pos_mode}]" if (z_type == 'INSPECTION' and pos_mode != 'CENTER') else ""

            if not rule_enabled:
                # Chế độ chỉ Highlight vùng quan tâm: KHÔNG phán định OK/NG
                is_zone_violated = False
            elif z_type == 'INSPECTION' and size_filter_active:
                # Chế độ INSPECTION có điều kiện kích thước (Width / Height) độc lập theo vùng:
                # Nguyên tắc NG LUÔN WIN: trong cùng vùng ROI, chỉ cần 1 đối tượng vi phạm => NG;
                # tất cả đối tượng trong vùng đều đạt mới OK.
                _, size_rule_desc = _evaluate_box_size_condition(0.0, 0.0, z)
                violating_dets = []
                passing_dets = []
                for dinfo in inside_dets:
                    sz_hit, _ = _evaluate_box_size_condition(dinfo['box_w'], dinfo['box_h'], z)
                    is_det_ng = sz_hit if cond_true_res == 'NG' else (not sz_hit)
                    if is_det_ng:
                        violating_dets.append(dinfo)
                    else:
                        passing_dets.append(dinfo)

                if inside_dets:
                    measured_sizes_summary = ", ".join(
                        f"{int(round(d['box_w']))}x{int(round(d['box_h']))}px"
                        for d in inside_dets[:4]
                    )
                    if len(inside_dets) > 4:
                        measured_sizes_summary += f" (+{len(inside_dets) - 4})"

                if cond_true_res == 'OK':
                    # Thỏa kích thước => OK, ngược lại => NG.
                    # Khi KHÔNG có đối tượng nào trong vùng ROI:
                    # - LABEL NG (VD: bui_chi): không xuất hiện nhãn lỗi => OK (sản phẩm sạch).
                    # - LABEL OK (VD: mh_a, lo_xo_ok): không xuất hiện linh kiện => NG (thiếu đối tượng).
                    if not inside_dets:
                        if target_role == 'NG_LABEL':
                            is_zone_violated = False
                        else:
                            is_zone_violated = True
                            violation_msg = (
                                f"{z_name}{pos_desc}{follow_desc}: Missing '{target_lbl_hud}' "
                                f"({size_rule_desc} -> OK)"
                            )
                    elif violating_dets:
                        is_zone_violated = True
                        v_sizes = ", ".join(
                            f"{_to_ascii_hud(d['name'])} {int(round(d['box_w']))}x{int(round(d['box_h']))}px"
                            for d in violating_dets[:3]
                        )
                        if len(violating_dets) > 3:
                            v_sizes += f" (+{len(violating_dets) - 3})"
                        violation_msg = (
                            f"{z_name}{pos_desc}{follow_desc}: {v_sizes} failed "
                            f"({size_rule_desc} -> OK)"
                        )
                        for dinfo in violating_dets:
                            dinfo['raw']['is_roi_violation'] = True
                            orig = dinfo['raw'].get('_orig_candidate')
                            if isinstance(orig, dict):
                                orig['color'] = (171, 33, 56)
                else:
                    # Mặc định (NG): Có bất kỳ đối tượng nào thỏa điều kiện kích thước => NG; không có => OK
                    if violating_dets:
                        is_zone_violated = True
                        v_sizes = ", ".join(
                            f"{_to_ascii_hud(d['name'])} {int(round(d['box_w']))}x{int(round(d['box_h']))}px"
                            for d in violating_dets[:3]
                        )
                        if len(violating_dets) > 3:
                            v_sizes += f" (+{len(violating_dets) - 3})"
                        violation_msg = (
                            f"{z_name}{pos_desc}{follow_desc}: {v_sizes} matched "
                            f"({size_rule_desc} -> NG)"
                        )
                        for dinfo in violating_dets:
                            dinfo['raw']['is_roi_violation'] = True
                            orig = dinfo['raw'].get('_orig_candidate')
                            if isinstance(orig, dict):
                                orig['color'] = (171, 33, 56)
            elif z_type == 'INSPECTION':
                # Điều kiện: có đối tượng chỉ định nằm trong vùng ROI (theo pos_mode)
                cond_hit = (len(inside_dets) > 0)
                if cond_true_res == 'OK':
                    # Thỏa điều kiện (có trong ROI) => OK, ngược lại (không có trong ROI) => NG
                    if not cond_hit:
                        is_zone_violated = True
                        violation_msg = f"{z_name}{pos_desc}{follow_desc}: Missing '{target_lbl_hud}' in ROI (0 -> NG)"
                else:
                    # Mặc định: Thỏa điều kiện (có trong ROI) => NG, ngược lại => OK
                    if cond_hit:
                        is_zone_violated = True
                        det_names = ", ".join(sorted({_to_ascii_hud(d['name']) for d in inside_dets}))
                        violation_msg = f"{z_name}{pos_desc}{follow_desc}: Detected {len(inside_dets)} defect(s) [{det_names}]"
                        for dinfo in inside_dets:
                            dinfo['raw']['is_roi_violation'] = True
                            orig = dinfo['raw'].get('_orig_candidate')
                            if isinstance(orig, dict):
                                orig['color'] = (171, 33, 56)
            elif z_type == 'PRESENCE':
                # Đánh giá số lượng theo toán tử chỉ định (!=, ==, >, <, >=, <=) và Phán định (NG / OK)
                det_cnt = len(inside_dets)
                cond_hit = _evaluate_count_condition(det_cnt, count_op, target_count)
                is_zone_violated = cond_hit if cond_true_res == 'NG' else (not cond_hit)
                role_tag = "NG-Obj" if target_role == 'NG_LABEL' else "OK-Obj"
                if is_zone_violated:
                    rule_dir = f"{cond_true_res}:{count_op}{target_count}"
                    violation_msg = (
                        f"{z_name}{follow_desc}: [{role_tag}] '{target_lbl_hud}' "
                        f"count={det_cnt} ({rule_dir}) -> NG"
                    )
                    for dinfo in inside_dets:
                        dinfo['raw']['is_roi_violation'] = True
                        orig = dinfo['raw'].get('_orig_candidate')
                        if isinstance(orig, dict):
                            orig['color'] = (171, 33, 56)
            elif z_type == 'EXCLUSION':
                # Vùng che: Chỉ thống kê số đối tượng được bỏ qua
                pass

            if is_zone_violated:
                task_violations.append(violation_msg)

            zone_statuses.append({
                'zone_name': z_name,
                'zone_type': z_type,
                'rule_enabled': rule_enabled,
                'condition_true_result': cond_true_res,
                'position_mode': pos_mode,
                'size_filter_enabled': size_filter_active,
                'size_rule_desc': size_rule_desc,
                'measured_sizes': measured_sizes_summary,
                'target_count': target_count,
                'count_operator': count_op,
                'target_role': target_role,
                'rect': rect,
                'target_label': target_lbl,
                'detected_count': len(inside_dets),
                'is_violated': is_zone_violated
            })

            # Bước 4: Vẽ trực quan vùng ROI lên ảnh với VIỀN NÉT ĐỨT (DASHED BORDER)
            if draw_overlay:
                rx1 = int(min(x1, x2) * img_w)
                ry1 = int(min(y1, y2) * img_h)
                rx2 = int(max(x1, x2) * img_w)
                ry2 = int(max(y1, y2) * img_h)

                follow_tag = f" @{anchor_lbl_hud}" if is_follow and anchor_lbl_hud else ""

                if not rule_enabled:
                    color = (0, 210, 255)  # Xanh Cyan nổi bật (RGB: Chỉ Highlight vùng quan tâm)
                    tag_str = f"[HIGHLIGHT{follow_tag}] {z_name}"
                elif z_type == 'EXCLUSION':
                    ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                    if ex_scope == 'OUTSIDE':
                        color = (168, 85, 247)  # Tím nổi bật (RGB: Bỏ qua ngoài ROI, chỉ giữ bên trong)
                        tag_str = f"[MASK-OUT{follow_tag}] {z_name}"
                    else:
                        color = (255, 140, 0)   # Cam trong hệ RGB (Mask/Bỏ qua bên trong ROI)
                        tag_str = f"[MASK-IN{follow_tag}] {z_name}"
                elif z_type == 'PRESENCE':
                    color = (0, 120, 255) if not is_zone_violated else (255, 0, 0)  # Xanh dương / Đỏ nếu vi phạm (RGB)
                    role_short = "NG" if target_role == 'NG_LABEL' else "OK"
                    tag_str = f"[PRESENCE|{role_short}{follow_tag}] {z_name} ({len(inside_dets)} | {cond_true_res}:{count_op}{target_count})"
                else:
                    color = (255, 0, 0) if is_zone_violated else (0, 200, 0)  # Đỏ nếu vi phạm / Xanh lá nếu đạt (RGB)
                    pos_tag = f"|{pos_mode}" if pos_mode != 'CENTER' else ""
                    j_tag = "|OK" if cond_true_res == 'OK' else ""
                    if size_filter_active and size_rule_desc:
                        role_tag_sz = "NG" if target_role == 'NG_LABEL' else "OK"
                        tag_str = f"[INSPECT|{role_tag_sz}{pos_tag}{follow_tag}] {z_name} ({size_rule_desc}=>{cond_true_res} | n={len(inside_dets)})"
                    else:
                        tag_str = f"[INSPECT{pos_tag}{j_tag}{follow_tag}] {z_name} ({len(inside_dets)})"

                tag_str = _to_ascii_hud(tag_str)

                # 1. Vẽ viền nét đứt (Dashed Rectangle) sắc nét và dày hơn giống trong dialog edit
                draw_dashed_rectangle(
                    annotated_img, (rx1, ry1), (rx2, ry2),
                    color=color, thickness=border_thickness,
                    dash_length=dash_len, gap_length=gap_len
                )

                # 2. Nếu là vùng bám nhãn: Vẽ thêm biểu tượng tâm ngắm (crosshair target) ở tâm ROI
                #    và đường nét đứt nối từ tâm nhãn Anchor tới tâm ROI nếu ở chế độ OFFSET
                if is_follow and anchor_lbl:
                    mcx = (rx1 + rx2) // 2
                    mcy = (ry1 + ry2) // 2
                    cross_len = max(8, int(10 * scale))
                    cv2.line(annotated_img, (mcx - cross_len, mcy), (mcx + cross_len, mcy), color, max(1, border_thickness - 1), cv2.LINE_AA)
                    cv2.line(annotated_img, (mcx, mcy - cross_len), (mcx, mcy + cross_len), color, max(1, border_thickness - 1), cv2.LINE_AA)
                    cv2.circle(annotated_img, (mcx, mcy), max(4, int(5 * scale)), color, max(1, border_thickness - 1), cv2.LINE_AA)
                    anchor_c = z.get('anchor_center')
                    if str(z.get('follow_mode') or '').upper() == 'OFFSET' and isinstance(anchor_c, (list, tuple)) and len(anchor_c) == 2:
                        ax_px = int(round(float(anchor_c[0]) * img_w))
                        ay_px = int(round(float(anchor_c[1]) * img_h))
                        if np.hypot(mcx - ax_px, mcy - ay_px) > 3.0:
                            _draw_dashed_line(annotated_img, (ax_px, ay_px), (mcx, mcy), (255, 220, 0), max(1, border_thickness - 1), dash_length=8, gap_length=6)
                            cv2.circle(annotated_img, (ax_px, ay_px), max(4, int(4 * scale)), (255, 220, 0), -1, cv2.LINE_AA)

                # 3. Vẽ nhãn badge tiêu đề vùng ROI tự co giãn theo kích thước ảnh & không tràn biên
                tag_fs = font_scale
                tag_ft = font_thick
                (tw, th), baseline = cv2.getTextSize(tag_str, cv2.FONT_HERSHEY_SIMPLEX, tag_fs, tag_ft)
                max_tag_w = max(80, int(img_w * 0.72) - tag_pad * 2)
                if tw > max_tag_w and tw > 0:
                    tag_fs = max(0.26, tag_fs * (max_tag_w / float(tw)))
                    tag_ft = 1 if tag_fs < 0.62 else max(1, tag_ft)
                    (tw, th), baseline = cv2.getTextSize(tag_str, cv2.FONT_HERSHEY_SIMPLEX, tag_fs, tag_ft)
                bx1 = max(0, min(rx1, img_w - tw - tag_pad * 2))
                bx2 = min(img_w - 1, bx1 + tw + tag_pad * 2)
                by1 = max(0, ry1 - th - tag_pad * 2)
                by2 = max(by1 + th + tag_pad * 2, ry1)
                cv2.rectangle(annotated_img, (bx1, by1), (bx2, by2), color, -1)
                cv2.putText(
                    annotated_img,
                    tag_str,
                    (bx1 + tag_pad, by2 - tag_pad),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    tag_fs,
                    (255, 255, 255),
                    tag_ft,
                    cv2.LINE_AA
                )

        # Đánh giá chung cho Task này
        task_pass = (len(task_violations) == 0)
        if not task_pass:
            all_pass = False

        # Mô tả hiển thị cho bảng HUD (English ASCII - tránh lỗi font cv2.putText)
        safe_task_name = _to_ascii_hud(task_name) or f"ROI-{task_id}"
        if not task_pass:
            desc_text = f"[{safe_task_name}] " + "; ".join(task_violations)
        else:
            inspect_zones_ok = [z for z in zone_statuses if z['zone_type'] == 'INSPECTION']
            inspect_size_ok = [z for z in inspect_zones_ok if z.get('size_filter_enabled')]
            inspect_plain_count = len(inspect_zones_ok) - len(inspect_size_ok)
            presence_zones_ok = [z for z in zone_statuses if z['zone_type'] == 'PRESENCE']
            mask_count = sum(1 for z in zone_statuses if z['zone_type'] == 'EXCLUSION')
            highlight_count = sum(1 for z in zone_statuses if z['zone_type'] == 'HIGHLIGHT')
            parts = []
            if inspect_size_ok:
                sz_details = ", ".join(
                    f"{z['zone_name']}:{z.get('measured_sizes') or '0'}"
                    for z in inspect_size_ok
                )
                parts.append(f"size({sz_details})")
            if inspect_plain_count:
                parts.append(f"{inspect_plain_count} inspect")
            if presence_zones_ok:
                p_details = ", ".join(
                    f"{z['zone_name']}={z['detected_count']}"
                    for z in presence_zones_ok
                )
                parts.append(f"presence({p_details})")
            if mask_count:
                parts.append(f"{mask_count} mask")
            if highlight_count:
                parts.append(f"{highlight_count} highlight")
            summary = ", ".join(parts) if parts else f"{len(zone_statuses)} zone(s)"
            desc_text = f"[{safe_task_name}] ROI PASS ({summary} OK)"

        # Xử lý thanh ghi PLC: BẢO VỆ NG THẮNG OK TUYỆT ĐỐI
        assign_reg = str(t.get('assign_register') or '').strip()
        val_state = t.get('value_state', 1)
        val_ok = t.get('value_bit_on', t.get('value_ok', 1))
        val_ng = t.get('value_bit_off', t.get('value_ng', 0))

        if assign_reg:
            if not task_pass:
                _ng_roi_registers.add(assign_reg)
                # BẢO VỆ NG: Xóa bỏ mọi giá trị OK đã thêm trước đó cho thanh ghi này
                plc_to_send = [(r, v) for r, v in plc_to_send if str(r).strip() != assign_reg]
                plc_to_send.append((assign_reg, val_ng))
            else:
                # BẢO VỆ NG: Chỉ thêm giá trị OK nếu thanh ghi này chưa từng bị NG bởi bất kỳ task nào trước đó
                if assign_reg not in _ng_roi_registers:
                    if not any(str(r).strip() == assign_reg for r, _ in plc_to_send):
                        plc_to_send.append((assign_reg, val_ok))
                else:
                    _log.warning("Task ROI '%s' (ID: %s) [OK] nhưng thanh ghi %s đã ghi nhận NG từ task khác -> Bảo vệ NG!", task_name, task_id, assign_reg)

        task_results.append({
            'task_id': task_id,
            'task_name': task_name,
            'task_type': 'ROI_ZONE_INSPECTION',
            'pass': task_pass,
            'is_ng': not task_pass,
            'status': 'OK' if task_pass else 'NG',
            'desc': desc_text,
            'text': desc_text,
            'violations': task_violations,
            'zone_statuses': zone_statuses,
            'assign_register': assign_reg,
            'value_state': val_state,
            'value_bit_on': val_ok,
            'value_bit_off': val_ng
        })

    return annotated_img, all_pass, task_results, plc_to_send

