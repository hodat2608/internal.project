# -*- coding: utf-8 -*-
"""
Module: obb_task_engine.py
Mục đích: Engine tính toán & kiểm tra chuyên biệt cho Rotation Box (OBB — Oriented Bounding Box).
Độc lập hoàn toàn với 3 task Bounding Box cũ:
  1. Chuẩn hóa góc nghiêng OBB theo trục cạnh dài (Long-Axis Orientation) về [-90°, +90°] hoặc [0°, 180°).
  2. Kiểm tra luật Góc Nghiêng (Angle Min .. Angle Max, hỗ trợ khoảng vắt qua biên ±90° / 0°).
  3. Kiểm tra Toán Tử Hình Học & Góc Tương Đối (ANGLE_DIFF tuần hoàn mod 180°, OBB_WIDTH/HEIGHT/AREA, DIST).
  4. Kiểm tra ROI Zone chuyên biệt cho OBB (đa giác 4 đỉnh chính xác + tùy chọn xoay ROI theo góc Anchor).
"""

import math
from typing import List, Dict, Any, Tuple, Optional
import cv2
import numpy as np

from app_logger.app_logger import get_logger

_log = get_logger('module_3.obb_task_engine')

# Màu vẽ chuẩn RGB (đồng bộ với toàn hệ thống VisionProInspector)
OBB_COLOR_OK = (0, 230, 60)
OBB_COLOR_NG = (255, 35, 50)
OBB_COLOR_EXCLUDED = (140, 140, 140)
OBB_COLOR_CYAN = (6, 182, 212)
OBB_COLOR_BLUE = (59, 130, 246)
OBB_COLOR_PURPLE = (168, 85, 247)
OBB_COLOR_YELLOW = (255, 220, 0)


# ==============================================================================
# 1. TOÁN HỌC GÓC ĐỘ & HÌNH HỌC OBB
# ==============================================================================

def normalize_obb_angle_deg(w_raw: float, h_raw: float, r_rad: float) -> Tuple[float, float, float, float]:
    """
    Chuẩn hóa góc từ Ultralytics OBB (xywhr: w, h, r_rad) theo trục cạnh dài (Long-Axis):
      - long_len  = max(w_raw, h_raw)
      - short_len = min(w_raw, h_raw)
      - Nếu w_raw >= h_raw: hướng trục dài là degrees(r_rad)
      - Nếu h_raw > w_raw:  hướng trục dài xoay thêm 90° (degrees(r_rad) + 90)
    Trả về:
      (angle_signed_90, angle_range_180, long_len, short_len)
      - angle_signed_90 trong (-90.0, +90.0]: 0° = nằm ngang, + = nghiêng chiều kim đồng hồ, - = ngược chiều
      - angle_range_180 trong [0.0, 180.0)
    """
    w_abs = max(0.0, float(w_raw))
    h_abs = max(0.0, float(h_raw))
    deg = math.degrees(float(r_rad))
    if h_abs > w_abs:
        deg += 90.0
        long_len, short_len = h_abs, w_abs
    else:
        long_len, short_len = w_abs, h_abs

    deg_180 = deg % 180.0
    if abs(deg_180 - 180.0) < 1e-6:
        deg_180 = 0.0

    deg_signed = deg_180 - 180.0 if deg_180 > 90.0 else deg_180
    if abs(deg_signed + 90.0) < 1e-6:
        deg_signed = 90.0

    return round(deg_signed, 2), round(deg_180, 2), round(long_len, 2), round(short_len, 2)


def get_candidate_angle(cand: Dict[str, Any], angle_mode: str = 'SIGNED_90') -> float:
    """Lấy góc nghiêng của detection OBB theo chế độ SIGNED_90 (-90..+90) hoặc RANGE_180 (0..180)."""
    mode = str(angle_mode or 'SIGNED_90').strip().upper()
    if mode == 'RANGE_180':
        if 'angle_180' in cand and cand['angle_180'] is not None:
            return float(cand['angle_180'])
        a = float(cand.get('angle_deg', 0.0) or 0.0)
        return round(a % 180.0, 2)
    if 'angle_deg' in cand and cand['angle_deg'] is not None:
        return float(cand['angle_deg'])
    a180 = float(cand.get('angle_180', 0.0) or 0.0) % 180.0
    return round(a180 - 180.0 if a180 > 90.0 else a180, 2)


def circular_angle_diff_180(angle_a_deg: float, angle_b_deg: float) -> float:
    """
    Khoảng cách góc nhỏ nhất giữa 2 trục đối xứng 180° (luôn nằm trong [0.0, 90.0]).
    VD: +89° và -89° => lệch nhau đúng 2.0° (không bị nhảy thành 178°).
    """
    diff = abs((float(angle_a_deg) - float(angle_b_deg)) % 180.0)
    return round(min(diff, 180.0 - diff), 2)


def signed_angle_delta_180(current_deg: float, ref_deg: float) -> float:
    """Góc xoay có dấu ngắn nhất từ ref_deg sang current_deg trong (-90°, +90°]."""
    delta = (float(current_deg) - float(ref_deg)) % 180.0
    if delta > 90.0:
        delta -= 180.0
    return delta


def is_angle_in_range(angle_deg: float, angle_min: float, angle_max: float, angle_mode: str = 'SIGNED_90') -> bool:
    """
    Kiểm tra góc có nằm trong khoảng [angle_min, angle_max] hay không.
    Hỗ trợ cả khoảng thông thường (min <= max, VD: -5..+5)
    và khoảng vắt qua biên ±90° hoặc 0°/180° (min > max, VD: +85..-85 cho vật dựng thẳng đứng).
    """
    a = float(angle_deg)
    lo = float(angle_min)
    hi = float(angle_max)
    eps = 1e-6
    if lo <= hi:
        return (lo - eps) <= a <= (hi + eps)
    # Wrap-around range across boundary (±90° hoặc 0°/180°)
    return (a >= lo - eps) or (a <= hi + eps)


def _get_obb_poly_px(cand: Dict[str, Any]) -> np.ndarray:
    """Trả về mảng float32 shape (4, 2) gồm 4 đỉnh OBB (fallback về AABB nếu thiếu obb_pts)."""
    pts = cand.get('obb_pts')
    if pts is not None and len(pts) == 4:
        return np.asarray(pts, dtype=np.float32).reshape((4, 2))
    x1 = float(cand.get('x1', cand.get('xmin', 0)))
    y1 = float(cand.get('y1', cand.get('ymin', 0)))
    x2 = float(cand.get('x2', cand.get('xmax', 0)))
    y2 = float(cand.get('y2', cand.get('ymax', 0)))
    return np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.float32)


def _get_obb_center_px(cand: Dict[str, Any]) -> Tuple[float, float]:
    if 'cx' in cand and 'cy' in cand:
        return float(cand['cx']), float(cand['cy'])
    poly = _get_obb_poly_px(cand)
    return float(poly[:, 0].mean()), float(poly[:, 1].mean())


def _point_in_poly(pt: Tuple[float, float], poly_px: np.ndarray) -> bool:
    return cv2.pointPolygonTest(poly_px.astype(np.float32), (float(pt[0]), float(pt[1])), False) >= 0.0


def _polygons_intersect(poly1: np.ndarray, poly2: np.ndarray) -> bool:
    """Kiểm tra 2 đa giác lồi 4 đỉnh có giao nhau hay không (chính xác bằng cv2.intersectConvexConvex)."""
    p1 = np.asarray(poly1, dtype=np.float32).reshape((-1, 2))
    p2 = np.asarray(poly2, dtype=np.float32).reshape((-1, 2))
    try:
        area, _ = cv2.intersectConvexConvex(p1, p2)
        if area > 1e-3:
            return True
    except Exception:
        pass
    for pt in p1:
        if _point_in_poly((float(pt[0]), float(pt[1])), p2):
            return True
    for pt in p2:
        if _point_in_poly((float(pt[0]), float(pt[1])), p1):
            return True
    return False


def is_obb_matching_zone(cand: Dict[str, Any], zone_poly_px: np.ndarray, position_mode: str = 'POLYGON_ANY') -> bool:
    """
    Kiểm tra đối tượng OBB có khớp với vùng ROI đa giác (thẳng hoặc đã xoay) hay không:
      - 'CENTER': tâm (cx, cy) nằm trong vùng ROI.
      - 'POLYGON_ANY': bất kỳ đỉnh/cạnh/phần diện tích nào của hộp xoay OBB chạm vào ROI.
      - 'POLYGON_ALL': toàn bộ 4 đỉnh của hộp xoay OBB nằm trọn bên trong ROI.
    """
    mode = str(position_mode or 'POLYGON_ANY').strip().upper()
    if mode == 'CENTER':
        return _point_in_poly(_get_obb_center_px(cand), zone_poly_px)
    obb_poly = _get_obb_poly_px(cand)
    if mode == 'POLYGON_ALL':
        return all(_point_in_poly((float(pt[0]), float(pt[1])), zone_poly_px) for pt in obb_poly)
    # Mặc định POLYGON_ANY
    return _polygons_intersect(obb_poly, zone_poly_px)


# ==============================================================================
# 2. PHÂN GIẢI ROI ĐỘNG CHO OBB (HỖ TRỢ XOAY ROI THEO GÓC NHÃN ANCHOR)
# ==============================================================================

def _rect_norm_to_poly_px(rect: List[float], img_w: int, img_h: int) -> np.ndarray:
    rx1, rx2 = min(rect[0], rect[2]) * img_w, max(rect[0], rect[2]) * img_w
    ry1, ry2 = min(rect[1], rect[3]) * img_h, max(rect[1], rect[3]) * img_h
    return np.array([[rx1, ry1], [rx2, ry1], [rx2, ry2], [rx1, ry2]], dtype=np.float32)


def _rotated_rect_poly_px(cx: float, cy: float, w_px: float, h_px: float, angle_deg: float) -> np.ndarray:
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    hw, hh = w_px / 2.0, h_px / 2.0
    local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    pts = []
    for lx, ly in local:
        px = cx + lx * cos_a - ly * sin_a
        py = cy + lx * sin_a + ly * cos_a
        pts.append([px, py])
    return np.array(pts, dtype=np.float32)


def resolve_dynamic_obb_zones(
    zones: List[Dict[str, Any]],
    obb_candidates: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> List[Dict[str, Any]]:
    """
    Phân giải danh sách vùng ROI cho OBB thành đa giác pixel 4 đỉnh (`poly_px`):
      - Cố định (`follow_label_enabled=False`): giữ nguyên hình chữ nhật đã vẽ.
      - Bám nhãn Anchor (`follow_label_enabled=True`):
        + `BBOX`: khớp nguyên 4 đỉnh đa giác xoay của nhãn Anchor!
        + `CENTER`: bám theo tâm Anchor, giữ kích thước ROI (và xoay theo góc Anchor nếu `follow_rotation=True`).
        + `OFFSET`: giữ nguyên vector độ lệch `(offset_dx, offset_dy)` từ tâm Anchor; nếu bật `follow_rotation=True`,
          cả vector độ lệch lẫn hình chữ nhật ROI đều xoay quanh tâm Anchor theo góc lệch `Δθ = anchor_angle - anchor_ref_angle`!
    """
    resolved = []
    max_w = max(1.0, float(img_w))
    max_h = max(1.0, float(img_h))

    for z in zones:
        rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            rect = [0.1, 0.1, 0.5, 0.5]

        if not z.get('follow_label_enabled'):
            dz = dict(z)
            dz['is_dynamic'] = False
            dz['matched_anchor'] = True
            dz['poly_px'] = _rect_norm_to_poly_px(rect, img_w, img_h)
            resolved.append(dz)
            continue

        anchor_lbl = str(z.get('anchor_label') or '').strip().lower()
        if not anchor_lbl:
            dz = dict(z)
            dz['is_dynamic'] = False
            dz['matched_anchor'] = True
            dz['poly_px'] = _rect_norm_to_poly_px(rect, img_w, img_h)
            resolved.append(dz)
            continue

        matching_anchors = [
            c for c in obb_candidates
            if str(c.get('label') or '').strip().lower() == anchor_lbl
        ]
        if not matching_anchors:
            unmatched = dict(z)
            unmatched['is_dynamic'] = True
            unmatched['matched_anchor'] = False
            unmatched['poly_px'] = None
            resolved.append(unmatched)
            continue

        follow_mode = str(z.get('follow_mode') or 'OFFSET').strip().upper()
        follow_rot = bool(z.get('follow_rotation', False))
        ref_angle = float(z.get('anchor_ref_angle', 0.0) or 0.0)
        zw_px = abs(rect[2] - rect[0]) * max_w
        zh_px = abs(rect[3] - rect[1]) * max_h

        for anc in matching_anchors:
            acx, acy = _get_obb_center_px(anc)
            anc_angle = get_candidate_angle(anc, 'SIGNED_90')
            delta_deg = signed_angle_delta_180(anc_angle, ref_angle) if follow_rot else 0.0

            if follow_mode == 'BBOX':
                poly_px = _get_obb_poly_px(anc).copy()
                target_cx, target_cy = acx, acy
            elif follow_mode == 'OFFSET':
                vx = float(z.get('offset_dx', 0.0) or 0.0) * max_w
                vy = float(z.get('offset_dy', 0.0) or 0.0) * max_h
                if follow_rot and abs(delta_deg) > 1e-4:
                    rad = math.radians(delta_deg)
                    cos_a, sin_a = math.cos(rad), math.sin(rad)
                    rvx = vx * cos_a - vy * sin_a
                    rvy = vx * sin_a + vy * cos_a
                    vx, vy = rvx, rvy
                target_cx = acx + vx
                target_cy = acy + vy
                poly_px = _rotated_rect_poly_px(target_cx, target_cy, zw_px, zh_px, delta_deg)
            else:  # CENTER
                target_cx, target_cy = acx, acy
                poly_px = _rotated_rect_poly_px(target_cx, target_cy, zw_px, zh_px, delta_deg)

            # Kẹp tọa độ an toàn trong khung ảnh
            poly_px[:, 0] = np.clip(poly_px[:, 0], 0.0, max_w - 1.0)
            poly_px[:, 1] = np.clip(poly_px[:, 1], 0.0, max_h - 1.0)

            dz = dict(z)
            dz['is_dynamic'] = True
            dz['matched_anchor'] = True
            dz['poly_px'] = poly_px
            dz['anchor_center_px'] = (acx, acy)
            dz['roi_center_px'] = (target_cx, target_cy)
            dz['applied_delta_deg'] = round(delta_deg, 2)
            resolved.append(dz)

    return resolved


# ==============================================================================
# 3. BỘ LỌC KHÔNG GIAN ROI OBB (TRƯỚC KHI ĐẾM BẢNG PARAMETERS)
# ==============================================================================

def _eval_count_op(count: int, op: str, target: int) -> bool:
    """Trả về True nếu THỎA điều kiện NG cho vùng PRESENCE."""
    op_s = str(op or '<').strip()
    if op_s == '!=':
        return count != target
    if op_s == '>':
        return count > target
    if op_s == '<':
        return count < target
    if op_s == '>=':
        return count >= target
    if op_s == '<=':
        return count <= target
    return count < target


def is_label_managed_by_obb_presence(label: str, obb_tasks: List[Dict[str, Any]]) -> bool:
    lbl_lower = str(label or '').strip().lower()
    if not lbl_lower or not obb_tasks:
        return False
    for t in obb_tasks:
        if not t.get('enabled', True):
            continue
        if t.get('task_type') != 'OBB_INSPECTION':
            continue
        cfg = t.get('obb_rule') or {}
        for z in (cfg.get('roi_zones') or []):
            if not bool(z.get('rule_enabled', True)):
                continue
            if str(z.get('zone_type') or '').strip().upper() != 'PRESENCE':
                continue
            tgt = str(z.get('target_label') or 'ALL').strip().lower()
            if tgt in ('all', '', 'tất cả') or tgt == lbl_lower:
                return True
    return False


def apply_obb_roi_spatial_filter(
    draw_candidates: List[Dict[str, Any]],
    obb_tasks: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    Lọc không gian OBB theo các vùng EXCLUSION (Trong/Ngoài) và INSPECTION của các Task OBB_INSPECTION.
    Trả về: (draw_candidates đã gắn cờ is_excluded / is_outside_roi, effective_names).
    """
    if not obb_tasks:
        return draw_candidates, [d['label'] for d in draw_candidates]

    ex_inside, ex_outside, insp_zones = [], [], []
    for t in obb_tasks:
        if not t.get('enabled', True) or t.get('task_type') != 'OBB_INSPECTION':
            continue
        cfg = t.get('obb_rule') or {}
        raw_zones = cfg.get('roi_zones') or []
        if not raw_zones:
            continue
        resolved = resolve_dynamic_obb_zones(raw_zones, draw_candidates, img_w, img_h)
        for rz in resolved:
            if not bool(rz.get('rule_enabled', True)):
                continue
            if rz.get('poly_px') is None:
                continue
            zt = str(rz.get('zone_type') or 'INSPECTION').strip().upper()
            if zt == 'EXCLUSION':
                scope = str(rz.get('exclusion_scope') or 'INSIDE').strip().upper()
                if scope == 'OUTSIDE':
                    ex_outside.append(rz)
                else:
                    ex_inside.append(rz)
            elif zt == 'INSPECTION':
                insp_zones.append(rz)

    if not ex_inside and not ex_outside and not insp_zones:
        return draw_candidates, [d['label'] for d in draw_candidates]

    effective_names = []
    for d in draw_candidates:
        lbl = str(d.get('label') or '').strip()
        lbl_low = lbl.lower()

        # 1a. EXCLUSION INSIDE
        excluded = False
        for ez in ex_inside:
            tgt = str(ez.get('target_label') or 'ALL').strip().lower()
            if tgt in ('all', '', 'tất cả', lbl_low):
                if is_obb_matching_zone(d, ez['poly_px'], ez.get('position_mode', 'POLYGON_ANY')):
                    excluded = True
                    break
        if excluded:
            d['is_excluded'] = True
            d['color'] = OBB_COLOR_EXCLUDED
            continue

        # 1b. EXCLUSION OUTSIDE (bỏ qua nếu nằm ngoài tất cả vùng keep)
        match_out = [
            ez for ez in ex_outside
            if str(ez.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', lbl_low)
        ]
        if match_out:
            inside_any = any(
                is_obb_matching_zone(d, ez['poly_px'], ez.get('position_mode', 'POLYGON_ANY'))
                for ez in match_out
            )
            if not inside_any:
                d['is_excluded'] = True
                d['is_outside_roi'] = True
                d['color'] = OBB_COLOR_EXCLUDED
                continue

        # 2. INSPECTION
        match_in = [
            iz for iz in insp_zones
            if str(iz.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', lbl_low)
        ]
        if match_in:
            in_any = any(
                is_obb_matching_zone(d, iz['poly_px'], iz.get('position_mode', 'POLYGON_ANY'))
                for iz in match_in
            )
            if not in_any:
                d['is_outside_roi'] = True
                d['color'] = OBB_COLOR_EXCLUDED
                continue

        d['is_roi_active'] = True
        effective_names.append(lbl)

    return draw_candidates, effective_names


# ==============================================================================
# 4. THỰC THI TOÀN BỘ TASK OBB_INSPECTION (ANGLE + RELATIONS + ROI)
# ==============================================================================

def _select_obb_instance(cands: List[Dict[str, Any]], strategy: str = 'BEST_CONF') -> Optional[Dict[str, Any]]:
    if not cands:
        return None
    st = str(strategy or 'BEST_CONF').strip().upper()
    if st == 'LEFTMOST':
        return min(cands, key=lambda c: _get_obb_center_px(c)[0])
    if st == 'RIGHTMOST':
        return max(cands, key=lambda c: _get_obb_center_px(c)[0])
    if st == 'TOPMOST':
        return min(cands, key=lambda c: _get_obb_center_px(c)[1])
    if st == 'BOTTOMMOST':
        return max(cands, key=lambda c: _get_obb_center_px(c)[1])
    return max(cands, key=lambda c: float(c.get('conf', 0.0)))


def _get_obb_param(cand: Dict[str, Any], param_name: str, angle_mode: str = 'SIGNED_90') -> float:
    p = str(param_name or 'ANGLE').strip().upper()
    if p == 'ANGLE':
        return get_candidate_angle(cand, angle_mode)
    if p in ('OBB_WIDTH', 'WIDTH', 'W', 'LONG_SIDE'):
        return float(cand.get('obb_w', abs(cand.get('x2', 0) - cand.get('x1', 0))))
    if p in ('OBB_HEIGHT', 'HEIGHT', 'H', 'SHORT_SIDE'):
        return float(cand.get('obb_h', abs(cand.get('y2', 0) - cand.get('y1', 0))))
    if p in ('OBB_AREA', 'AREA'):
        return float(cand.get('obb_area', 0.0))
    cx, cy = _get_obb_center_px(cand)
    if p in ('CENTER_X', 'CX'):
        return cx
    if p in ('CENTER_Y', 'CY'):
        return cy
    return 0.0


def _compare_numeric(lhs: float, op: str, rhs: float, min_v: float = 0.0, max_v: float = 0.0) -> bool:
    op_s = str(op or '>').strip().upper()
    if op_s == 'BETWEEN':
        return min(min_v, max_v) <= lhs <= max(min_v, max_v)
    if op_s == '>':
        return lhs > rhs
    if op_s == '>=':
        return lhs >= rhs
    if op_s == '<':
        return lhs < rhs
    if op_s == '<=':
        return lhs <= rhs
    if op_s == '==':
        return abs(lhs - rhs) < 1e-4
    if op_s == '!=':
        return abs(lhs - rhs) >= 1e-4
    return False


def _draw_dashed_line_rgb(img: np.ndarray, p1: Tuple[int, int], p2: Tuple[int, int], color: Tuple[int, int, int], thickness: int = 2, dash: int = 10, gap: int = 6):
    x1, y1 = int(p1[0]), int(p1[1])
    x2, y2 = int(p2[0]), int(p2[1])
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 1.0:
        return
    dx = (x2 - x1) / dist
    dy = (y2 - y1) / dist
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        cv2.line(
            img,
            (int(round(x1 + dx * pos)), int(round(y1 + dy * pos))),
            (int(round(x1 + dx * end)), int(round(y1 + dy * end))),
            color,
            thickness,
            cv2.LINE_AA,
        )
        pos += dash + gap


def _draw_dashed_poly_rgb(img: np.ndarray, poly_px: np.ndarray, color: Tuple[int, int, int], thickness: int = 2):
    pts = np.asarray(poly_px, dtype=np.int32).reshape((-1, 2))
    n = len(pts)
    for i in range(n):
        p1 = (int(pts[i][0]), int(pts[i][1]))
        p2 = (int(pts[(i + 1) % n][0]), int(pts[(i + 1) % n][1]))
        _draw_dashed_line_rgb(img, p1, p2, color, thickness=thickness)


def evaluate_obb_tasks(
    image_rgb: np.ndarray,
    draw_candidates: List[Dict[str, Any]],
    obb_tasks: List[Dict[str, Any]],
    key_model: tuple = None,
    draw_overlay: bool = True,
) -> Tuple[np.ndarray, bool, List[Dict[str, Any]], List[Tuple[str, Any]]]:
    """
    Thực thi toàn bộ các Task loại OBB_INSPECTION:
      1. Angle Rules (kiểm tra góc nghiêng từng nhãn so với [Angle_Min .. Angle_Max])
      2. Relation Rules (góc tương đối ANGLE_DIFF mod 180°, khoảng cách & kích thước thực OBB)
      3. OBB ROI Zone Rules (INSPECTION / EXCLUSION / PRESENCE / HIGHLIGHT + xoay theo Anchor)
    Trả về: (annotated_img_rgb, all_pass, task_results, plc_to_send)
    """
    if not obb_tasks:
        return image_rgb, True, [], []

    img_h, img_w = image_rgb.shape[:2]
    annotated = image_rgb.copy() if draw_overlay else image_rgb
    all_pass = True
    task_results = []
    plc_to_send = []
    ng_regs = set()

    ref_dim = (float(img_w) + float(img_h)) / 2.0
    scale = max(0.25, min(2.2, ref_dim / 1600.0))
    line_th = max(1, int(round(2.4 * scale)))
    font_scale = max(0.28, min(1.60, 0.85 * scale))
    font_th = 1 if font_scale < 0.62 else max(2, int(round(2.2 * scale)))
    text_pad = max(2, int(round(5.0 * scale)))
    placed_rects: List[Tuple[int, int, int, int]] = []

    def _draw_obb_text(text_str: str, ax: int, ay: int, color_rgb: Tuple[int, int, int], max_w_ratio: float = 0.68):
        import unicodedata
        s = str(text_str or '').replace('đ', 'd').replace('Đ', 'D').replace('°', 'deg').replace('²', '2')
        safe = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c) and 32 <= ord(c) <= 126)
        if not safe:
            return
        fs, ft = font_scale, font_th
        (tw, th), bl = cv2.getTextSize(safe, cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        max_w = max(80, int(img_w * max_w_ratio) - text_pad * 2)
        if tw > max_w and tw > 0:
            fs = max(0.26, fs * (max_w / float(tw)))
            ft = 1 if fs < 0.62 else max(1, ft)
            (tw, th), bl = cv2.getTextSize(safe, cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        tx = max(text_pad + 2, min(int(ax), img_w - tw - text_pad - 2))
        ty = max(th + text_pad + 2, min(int(ay), img_h - bl - text_pad - 2))
        bh = th + bl + text_pad * 2 + 2

        def _mk(cy: int):
            return (tx - text_pad, cy - th - text_pad, tx + tw + text_pad, cy + bl + max(2, text_pad // 2))

        def _hit(r1, r2):
            return not (r1[2] <= r2[0] or r1[0] >= r2[2] or r1[3] <= r2[1] or r1[1] >= r2[3])

        rect = _mk(ty)
        if any(_hit(rect, pr) for pr in placed_rects):
            for k in range(1, 6):
                ok_pos = False
                for sign in (-1, 1):
                    cy = ty + sign * k * (bh + 3)
                    if cy - th - text_pad >= 2 and cy + bl + text_pad <= img_h - 2:
                        cr = _mk(cy)
                        if not any(_hit(cr, pr) for pr in placed_rects):
                            ty, rect, ok_pos = cy, cr, True
                            break
                if ok_pos:
                    break
        placed_rects.append(rect)
        cv2.rectangle(annotated, (max(0, rect[0]), max(0, rect[1])), (min(img_w - 1, rect[2]), min(img_h - 1, rect[3])), (20, 20, 30), -1)
        cv2.putText(annotated, safe, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, fs, color_rgb, ft, cv2.LINE_AA)

    # Chỉ xét các đối tượng OBB chưa bị loại bỏ bởi vùng EXCLUSION / ngoài INSPECTION
    active_cands = [d for d in draw_candidates if not d.get('is_excluded') and not d.get('is_outside_roi')]

    for task in obb_tasks:
        if not task.get('enabled', True) or task.get('task_type') != 'OBB_INSPECTION':
            continue

        task_name = str(task.get('task_name') or f"OBB_Task_{task.get('id', '')}")
        action_on_fail = str(task.get('action_on_fail') or 'NG').strip().upper()
        cfg = task.get('obb_rule') or {}
        default_angle_mode = str(cfg.get('angle_display_mode') or 'SIGNED_90').strip().upper()

        angle_rules = cfg.get('angle_rules') or []
        relation_rules = cfg.get('relation_rules') or []
        roi_zones_raw = cfg.get('roi_zones') or []

        task_pass = True
        details = []
        hud_items = []

        # ------------------------------------------------------------------
        # PHẦN A: KIỂM TRA LUẬT GÓC NGHIÊNG (ANGLE RULES)
        # ------------------------------------------------------------------
        for ar in angle_rules:
            if not ar.get('enabled', True):
                continue
            r_name = str(ar.get('name') or 'Angle Rule')
            tgt_lbl = str(ar.get('target_label') or 'ALL').strip()
            tgt_low = tgt_lbl.lower()
            a_mode = str(ar.get('angle_mode') or default_angle_mode).strip().upper()
            a_min = float(ar.get('angle_min', -5.0))
            a_max = float(ar.get('angle_max', 5.0))
            cond_mode = str(ar.get('condition_mode') or 'INSIDE_OK').strip().upper()

            matched = [
                c for c in active_cands
                if tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low
            ]
            ok_hits = []
            ng_hits = []
            for c in matched:
                ang = get_candidate_angle(c, a_mode)
                in_rng = is_angle_in_range(ang, a_min, a_max, a_mode)
                is_obj_ok = in_rng if cond_mode == 'INSIDE_OK' else (not in_rng)
                ang_fmt = f"{ang:+.1f}deg" if a_mode == 'SIGNED_90' else f"{ang:.1f}deg"
                if not is_obj_ok:
                    c['color'] = OBB_COLOR_NG
                    c['angle_ng'] = True
                    c['angle_ng_reason'] = ang_fmt
                    ng_hits.append(f"{c.get('label')}({ang_fmt})")
                else:
                    ok_hits.append(f"{c.get('label')}({ang_fmt})")

            lim_str = f"[{a_min:g}..{a_max:g}deg]" if cond_mode == 'INSIDE_OK' else f"[OUT {a_min:g}..{a_max:g}deg]"
            if ng_hits:
                task_pass = False
                shown_ng = ', '.join(ng_hits[:4]) + (f" +{len(ng_hits) - 4}" if len(ng_hits) > 4 else "")
                details.append(f"[Angle NG] {r_name}: {shown_ng} {lim_str}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'NG',
                    'is_ng': True,
                    'text': f"{task_name} | {r_name}: {shown_ng} {lim_str}",
                })
            elif ok_hits:
                shown_ok = ', '.join(ok_hits[:4]) + (f" +{len(ok_hits) - 4}" if len(ok_hits) > 4 else "")
                details.append(f"[Angle OK] {r_name}: {shown_ok} {lim_str}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK',
                    'is_ng': False,
                    'text': f"{task_name} | {r_name}: {shown_ok} {lim_str}",
                })
            else:
                details.append(f"[Angle OK] {r_name}: 0 obj {lim_str}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK',
                    'is_ng': False,
                    'text': f"{task_name} | {r_name}: 0 obj {lim_str}",
                })

        # ------------------------------------------------------------------
        # PHẦN B: TOÁN TỬ HÌNH HỌC & GÓC TƯƠNG ĐỐI (RELATION RULES)
        # ------------------------------------------------------------------
        for rr in relation_rules:
            if not rr.get('enabled', True):
                continue
            r_name = str(rr.get('name') or 'OBB Relation')
            lbl1 = str(rr.get('label_1') or '').strip()
            lbl2 = str(rr.get('label_2') or '').strip()
            p1 = str(rr.get('param_1') or 'ANGLE').strip().upper()
            p2 = str(rr.get('param_2') or 'ANGLE').strip().upper()
            op = str(rr.get('operator') or 'ANGLE_DIFF_>').strip().upper()
            tgt_type = str(rr.get('target_type') or 'LABEL').strip().upper()
            sel1 = str(rr.get('instance_select_1') or 'BEST_CONF').strip().upper()
            sel2 = str(rr.get('instance_select_2') or 'BEST_CONF').strip().upper()
            thresh = float(rr.get('threshold', 5.0) or 0.0)
            min_v = float(rr.get('min_value', 0.0) or 0.0)
            max_v = float(rr.get('max_value', 5.0) or 0.0)
            true_res = str(rr.get('condition_true_result') or 'NG').strip().upper()

            list1 = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl1.lower()]
            if not list1:
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK',
                    'is_ng': False,
                    'text': f"{task_name} | {r_name}: 0 '{lbl1}'",
                })
                continue
            obj1 = _select_obb_instance(list1, sel1)
            if obj1 is None:
                continue

            if op.startswith('ANGLE_DIFF_'):
                comp = op.replace('ANGLE_DIFF_', '')
                list2 = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl2.lower()]
                obj2 = _select_obb_instance(list2, sel2)
                if obj2 is None:
                    hud_items.append({
                        'type': 'OBB_TASK',
                        'label': task_name,
                        'status': 'OK',
                        'is_ng': False,
                        'text': f"{task_name} | {r_name}: 0 '{lbl2}'",
                    })
                    continue
                ang1 = get_candidate_angle(obj1, default_angle_mode)
                ang2 = get_candidate_angle(obj2, default_angle_mode)
                diff_deg = circular_angle_diff_180(ang1, ang2)
                cond_matched = _compare_numeric(diff_deg, comp, thresh, min_v, max_v)
                rule_ok = (not cond_matched) if true_res == 'NG' else cond_matched
                lim_s = f"[{min_v:g}..{max_v:g}deg]" if comp == 'BETWEEN' else f"[{comp}{thresh:g}deg]"
                meas_txt = f"dA({lbl1},{lbl2})={diff_deg:.1f}deg {lim_s}"
                if not rule_ok:
                    task_pass = False
                    obj1['color'] = OBB_COLOR_NG
                    obj2['color'] = OBB_COLOR_NG
                    details.append(f"[Rel NG] {r_name}: {meas_txt}")
                else:
                    details.append(f"[Rel OK] {r_name}: {meas_txt}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK' if rule_ok else 'NG',
                    'is_ng': not rule_ok,
                    'text': f"{task_name} | {r_name}: {meas_txt}",
                })

                if draw_overlay:
                    c1 = _get_obb_center_px(obj1)
                    c2 = _get_obb_center_px(obj2)
                    clr = OBB_COLOR_OK if rule_ok else OBB_COLOR_NG
                    _draw_dashed_line_rgb(annotated, (int(c1[0]), int(c1[1])), (int(c2[0]), int(c2[1])), OBB_COLOR_YELLOW, max(1, line_th - 1))
                    mid = (int((c1[0] + c2[0]) / 2), int((c1[1] + c2[1]) / 2))
                    _draw_obb_text(f"dA={diff_deg:.1f}deg", mid[0] + 4, mid[1] - 4, clr)

            elif op.startswith('DIST_'):
                comp = op.replace('DIST_', '')
                list2 = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl2.lower()]
                obj2 = _select_obb_instance(list2, sel2)
                if obj2 is None:
                    hud_items.append({
                        'type': 'OBB_TASK',
                        'label': task_name,
                        'status': 'OK',
                        'is_ng': False,
                        'text': f"{task_name} | {r_name}: 0 '{lbl2}'",
                    })
                    continue
                c1 = _get_obb_center_px(obj1)
                c2 = _get_obb_center_px(obj2)
                dist_px = round(math.hypot(c2[0] - c1[0], c2[1] - c1[1]), 1)
                cond_matched = _compare_numeric(dist_px, comp, thresh, min_v, max_v)
                rule_ok = (not cond_matched) if true_res == 'NG' else cond_matched
                lim_s = f"[{min_v:g}..{max_v:g}px]" if comp == 'BETWEEN' else f"[{comp}{thresh:g}px]"
                meas_txt = f"Dist({lbl1},{lbl2})={dist_px:.1f}px {lim_s}"
                if not rule_ok:
                    task_pass = False
                    obj1['color'] = OBB_COLOR_NG
                    obj2['color'] = OBB_COLOR_NG
                    details.append(f"[Dist NG] {r_name}: {meas_txt}")
                else:
                    details.append(f"[Dist OK] {r_name}: {meas_txt}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK' if rule_ok else 'NG',
                    'is_ng': not rule_ok,
                    'text': f"{task_name} | {r_name}: {meas_txt}",
                })

                if draw_overlay:
                    clr = OBB_COLOR_OK if rule_ok else OBB_COLOR_NG
                    cv2.line(annotated, (int(c1[0]), int(c1[1])), (int(c2[0]), int(c2[1])), clr, line_th, cv2.LINE_AA)
                    mid = (int((c1[0] + c2[0]) / 2), int((c1[1] + c2[1]) / 2))
                    _draw_obb_text(f"{dist_px:.1f}px", mid[0] + 4, mid[1] - 4, clr)

            else:
                lhs = _get_obb_param(obj1, p1, default_angle_mode)
                if tgt_type == 'CONSTANT' or not lbl2:
                    rhs = thresh
                else:
                    list2 = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl2.lower()]
                    obj2 = _select_obb_instance(list2, sel2)
                    if obj2 is None:
                        hud_items.append({
                            'type': 'OBB_TASK',
                            'label': task_name,
                            'status': 'OK',
                            'is_ng': False,
                            'text': f"{task_name} | {r_name}: 0 '{lbl2}'",
                        })
                        continue
                    rhs = _get_obb_param(obj2, p2, default_angle_mode)

                cond_matched = _compare_numeric(lhs, op, rhs, min_v, max_v)
                rule_ok = (not cond_matched) if true_res == 'NG' else cond_matched
                unit = "deg" if p1 == 'ANGLE' else ("px2" if p1 == 'OBB_AREA' else "px")
                lim_s = f"[{min_v:g}..{max_v:g}{unit}]" if op == 'BETWEEN' else f"[{op}{rhs:.1f}{unit}]"
                meas_txt = f"{lbl1}.{p1}={lhs:.1f}{unit} {lim_s}"
                if not rule_ok:
                    task_pass = False
                    obj1['color'] = OBB_COLOR_NG
                    details.append(f"[Rel NG] {r_name}: {meas_txt}")
                else:
                    details.append(f"[Rel OK] {r_name}: {meas_txt}")
                hud_items.append({
                    'type': 'OBB_TASK',
                    'label': task_name,
                    'status': 'OK' if rule_ok else 'NG',
                    'is_ng': not rule_ok,
                    'text': f"{task_name} | {r_name}: {meas_txt}",
                })

        # ------------------------------------------------------------------
        # PHẦN C: VÙNG ROI CHUYÊN BIỆT CHO OBB (HỖ TRỢ XOAY THEO ANCHOR)
        # ------------------------------------------------------------------
        if roi_zones_raw:
            resolved_zones = resolve_dynamic_obb_zones(roi_zones_raw, draw_candidates, img_w, img_h)
            for z in resolved_zones:
                z_name = str(z.get('name') or 'OBB ROI')
                rule_en = bool(z.get('rule_enabled', True))
                z_type = str(z.get('zone_type') or 'INSPECTION').strip().upper()
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                tgt_lbl = str(z.get('target_label') or 'ALL').strip()
                tgt_low = tgt_lbl.lower()
                pos_mode = str(z.get('position_mode') or 'POLYGON_ANY').strip().upper()
                poly_px = z.get('poly_px')

                if not z.get('matched_anchor', True) or poly_px is None:
                    if rule_en and z_type == 'PRESENCE':
                        t_cnt = int(z.get('target_count', 1))
                        c_op = str(z.get('count_operator') or '<').strip()
                        if _eval_count_op(0, c_op, t_cnt):
                            task_pass = False
                            details.append(f"[ROI NG] {z_name}: thiếu nhãn định vị '{z.get('anchor_label')}'")
                            hud_items.append({
                                'type': 'OBB_TASK',
                                'label': task_name,
                                'status': 'NG',
                                'is_ng': True,
                                'text': f"{task_name} | ROI {z_name}: missing anchor '{z.get('anchor_label')}'",
                            })
                    continue

                zone_ok = True
                zone_tag = z_name
                if z.get('is_dynamic') and z.get('follow_rotation'):
                    zone_tag += f" ({z.get('applied_delta_deg', 0.0):+.1f}deg)"

                if not rule_en:
                    z_color = OBB_COLOR_CYAN
                    zone_tag += " [HIGHLIGHT]"
                elif z_type == 'EXCLUSION':
                    z_color = OBB_COLOR_PURPLE if ex_scope == 'OUTSIDE' else OBB_COLOR_NG
                    zone_tag += " [MASK OUT]" if ex_scope == 'OUTSIDE' else " [MASK IN]"
                elif z_type == 'PRESENCE':
                    t_cnt = int(z.get('target_count', 1))
                    c_op = str(z.get('count_operator') or '<').strip()
                    matched_in = [
                        c for c in draw_candidates
                        if not c.get('is_excluded')
                        and (tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low)
                        and is_obb_matching_zone(c, poly_px, pos_mode)
                    ]
                    cnt = len(matched_in)
                    if _eval_count_op(cnt, c_op, t_cnt):
                        zone_ok = False
                        task_pass = False
                        for c in matched_in:
                            if str(z.get('target_role') or 'OK_LABEL').upper() == 'NG_LABEL':
                                c['color'] = OBB_COLOR_NG
                        details.append(f"[ROI NG] {z_name}: {tgt_lbl}={cnt} ({c_op}{t_cnt})")
                    else:
                        details.append(f"[ROI OK] {z_name}: {tgt_lbl}={cnt}")
                    hud_items.append({
                        'type': 'OBB_TASK',
                        'label': task_name,
                        'status': 'OK' if zone_ok else 'NG',
                        'is_ng': not zone_ok,
                        'text': f"{task_name} | ROI {z_name}: {tgt_lbl} sl={cnt} (NG:{c_op}{t_cnt})",
                    })
                    z_color = OBB_COLOR_BLUE if zone_ok else OBB_COLOR_NG
                    zone_tag += f" [{cnt} {'OK' if zone_ok else 'NG'}]"
                else:  # INSPECTION
                    hits = [
                        c for c in active_cands
                        if (tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low)
                        and is_obb_matching_zone(c, poly_px, pos_mode)
                    ]
                    if hits:
                        zone_ok = False
                        task_pass = False
                        for c in hits:
                            c['color'] = OBB_COLOR_NG
                        details.append(f"[ROI NG] {z_name}: phát hiện {len(hits)} lỗi")
                    else:
                        details.append(f"[ROI OK] {z_name}: 0 lỗi")
                    hud_items.append({
                        'type': 'OBB_TASK',
                        'label': task_name,
                        'status': 'OK' if zone_ok else 'NG',
                        'is_ng': not zone_ok,
                        'text': f"{task_name} | ROI {z_name}: {tgt_lbl} sl={len(hits)}",
                    })
                    z_color = OBB_COLOR_OK if zone_ok else OBB_COLOR_NG
                    zone_tag += f" [{'OK' if zone_ok else 'NG'}]"

                if draw_overlay:
                    pts_i = poly_px.astype(np.int32).reshape((-1, 1, 2))
                    if (not rule_en) or z_type == 'EXCLUSION':
                        _draw_dashed_poly_rgb(annotated, poly_px, z_color, thickness=line_th)
                    else:
                        cv2.polylines(annotated, [pts_i], isClosed=True, color=z_color, thickness=line_th, lineType=cv2.LINE_AA)

                    # Vẽ đường nối vàng nét đứt từ tâm Anchor đến tâm ROI khi dùng OFFSET
                    if z.get('is_dynamic') and str(z.get('follow_mode') or '').upper() == 'OFFSET':
                        ac = z.get('anchor_center_px')
                        rc = z.get('roi_center_px')
                        if ac and rc:
                            _draw_dashed_line_rgb(annotated, (int(ac[0]), int(ac[1])), (int(rc[0]), int(rc[1])), OBB_COLOR_YELLOW, max(1, line_th - 1))
                            cv2.circle(annotated, (int(ac[0]), int(ac[1])), max(3, int(4 * scale)), OBB_COLOR_YELLOW, -1, cv2.LINE_AA)

                    tx = int(np.min(poly_px[:, 0]))
                    ty = max(14, int(np.min(poly_px[:, 1])) - 6)
                    _draw_obb_text(zone_tag, tx, ty, z_color)

        # Tổng hợp kết quả Task & PLC
        effective_pass = task_pass if action_on_fail == 'NG' else True
        if not effective_pass:
            all_pass = False

        reg = str(task.get('assign_register') or '').strip()
        v_ok = task.get('value_ok', task.get('Value_OK', task.get('value_bit_on', 1)))
        v_ng = task.get('value_ng', task.get('Value_NG', task.get('value_bit_off', 0)))
        if reg and any(ch.isdigit() for ch in reg):
            if not task_pass:
                ng_regs.add(reg)
                # Loại bỏ mọi giá trị OK đã thêm trước đó cho cùng thanh ghi reg (NG LUÔN WIN)
                plc_to_send = [(r, v) for (r, v) in plc_to_send if r != reg]
                plc_to_send.append((reg, v_ng))
            elif reg not in ng_regs:
                plc_to_send.append((reg, v_ok))

        task_results.append({
            'task_id': task.get('id'),
            'task_name': task_name,
            'task_type': 'OBB_INSPECTION',
            'passed': task_pass,
            'effective_pass': effective_pass,
            'details': details,
            'hud_items': hud_items,
            'register': reg,
            'value_ok': v_ok,
            'value_ng': v_ng,
        })

    return annotated, all_pass, task_results, plc_to_send
